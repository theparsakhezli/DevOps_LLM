"""Dense vector matrix (ADR-002): a contiguous, L2-normalised float32 matrix saved as .npy
and memory-mapped at query time, with a parallel array of chunk row ids. Exact cosine
search is a single matrix-vector product.
"""

from __future__ import annotations

import contextlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt

from devopsllm.store.db import KnowledgeStore

F32 = npt.NDArray[np.float32]


@dataclass
class VectorIndex:
    matrix: F32  # (n, dim), rows L2-normalised
    ids: npt.NDArray[np.int64]  # chunk row ids, aligned with matrix rows
    model: str

    @property
    def dim(self) -> int:
        return int(self.matrix.shape[1]) if self.matrix.ndim == 2 else 0

    def search(
        self, query: F32, k: int = 50, mask: npt.NDArray[np.bool_] | None = None
    ) -> list[tuple[int, float]]:
        if len(self.ids) == 0:
            return []
        scores = self.matrix @ query.astype(np.float32)
        if mask is not None:
            scores = np.where(mask, scores, -np.inf)
        k = min(k, len(scores))
        top = np.argpartition(-scores, k - 1)[:k]
        top = top[np.argsort(-scores[top])]
        return [(int(self.ids[i]), float(scores[i])) for i in top if np.isfinite(scores[i])]


def _pointer(directory: Path) -> Path:
    return directory / "vectors.json"


def build_vector_index(store: KnowledgeStore, directory: Path, model: str, dim: int) -> int:
    """Materialise vectors for all canonical chunks into a new generation of .npy files.

    Each build writes `vectors-<gen>.npy` / `vector_ids-<gen>.npy` and then atomically
    replaces the `vectors.json` pointer. Readers that still memory-map an older generation
    keep working (on Windows a mapped file cannot be replaced); old generations are
    removed best-effort.
    """
    ids: list[int] = []
    rows: list[F32] = []
    for cid, blob in store.iter_index_vectors(model):
        v = np.frombuffer(blob, dtype="<f4")
        if v.shape[0] != dim:
            raise RuntimeError(f"vector for chunk {cid} has dim {v.shape[0]}, expected {dim}")
        ids.append(cid)
        rows.append(v)
    matrix = np.vstack(rows).astype(np.float32) if rows else np.zeros((0, dim), np.float32)
    directory.mkdir(parents=True, exist_ok=True)
    gen = f"{time.time_ns():x}"
    mname, iname = f"vectors-{gen}.npy", f"vector_ids-{gen}.npy"
    np.save(directory / mname, matrix)
    np.save(directory / iname, np.asarray(ids, dtype=np.int64))
    pointer = _pointer(directory)
    tmp = pointer.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps({"model": model, "dim": dim, "count": len(ids), "matrix": mname, "ids": iname}),
        encoding="utf-8",
    )
    tmp.replace(pointer)
    for old in [*directory.glob("vectors-*.npy"), *directory.glob("vector_ids-*.npy")]:
        if old.name not in (mname, iname):
            with contextlib.suppress(OSError):  # still mapped by a reader: retry next build
                old.unlink()
    return len(ids)


def load_vector_index(directory: Path) -> VectorIndex | None:
    pointer = _pointer(directory)
    if not pointer.exists():
        return None
    meta = json.loads(pointer.read_text(encoding="utf-8"))
    matrix = np.load(directory / meta["matrix"], mmap_mode="r")
    ids = np.load(directory / meta["ids"])
    return VectorIndex(matrix=matrix, ids=ids, model=str(meta["model"]))
