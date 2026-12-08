"""Dense vector matrix (ADR-002): a contiguous, L2-normalised float32 matrix saved as .npy
and memory-mapped at query time. Exact cosine search is a single matrix-vector product.

Rows are keyed by **embed_key** (sha256 of model + chunk header + text), not by chunk row
id. Row ids change whenever a document is re-chunked, so an index keyed by them would point
at the wrong chunks between a re-chunk and the next index rebuild. An embed_key always
identifies the same text: a stale index can only be *incomplete* (new text not yet
searchable, removed text resolving to nothing), never wrong.
"""

from __future__ import annotations

import contextlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import numpy.typing as npt

from devopsllm.store.db import KnowledgeStore

F32 = npt.NDArray[np.float32]


@dataclass
class VectorIndex:
    matrix: F32  # (n, dim), rows L2-normalised
    keys: npt.NDArray[np.uint8]  # (n, 32) sha256 digests of embed_keys, aligned with rows
    model: str
    _row_of: dict[str, int] = field(default_factory=dict, repr=False)

    @property
    def dim(self) -> int:
        return int(self.matrix.shape[1]) if self.matrix.ndim == 2 else 0

    def __len__(self) -> int:
        return int(self.keys.shape[0])

    def key(self, row: int) -> str:
        return bytes(self.keys[row]).hex()

    def mask_for(self, embed_keys: set[str]) -> npt.NDArray[np.bool_]:
        """Boolean row mask selecting the given embed_keys (metadata pre-filtering)."""
        if not self._row_of:
            self._row_of = {self.key(i): i for i in range(len(self))}
        mask = np.zeros(len(self), dtype=bool)
        rows = [self._row_of[k] for k in embed_keys if k in self._row_of]
        mask[rows] = True
        return mask

    def search(
        self, query: F32, k: int = 50, mask: npt.NDArray[np.bool_] | None = None
    ) -> list[tuple[str, float]]:
        """Top-k (embed_key, cosine) pairs."""
        if len(self) == 0:
            return []
        scores = self.matrix @ query.astype(np.float32)
        if mask is not None:
            scores = np.where(mask, scores, -np.inf)
        k = min(k, len(scores))
        top = np.argpartition(-scores, k - 1)[:k]
        top = top[np.argsort(-scores[top])]
        return [(self.key(int(i)), float(scores[i])) for i in top if np.isfinite(scores[i])]


def _pointer(directory: Path) -> Path:
    return directory / "vectors.json"


def build_vector_index(store: KnowledgeStore, directory: Path, model: str, dim: int) -> int:
    """Materialise vectors for all canonical chunks into a new generation of .npy files.

    Each build writes `vectors-<gen>.npy` / `vector_keys-<gen>.npy` and then atomically
    replaces the `vectors.json` pointer. Readers that still memory-map an older generation
    keep working (on Windows a mapped file cannot be replaced); old generations are
    removed best-effort.
    """
    keys: list[bytes] = []
    rows: list[F32] = []
    for key, blob in store.iter_index_vectors(model):
        v = np.frombuffer(blob, dtype="<f4")
        if v.shape[0] != dim:
            raise RuntimeError(f"vector for {key} has dim {v.shape[0]}, expected {dim}")
        keys.append(bytes.fromhex(key))
        rows.append(v)
    matrix = np.vstack(rows).astype(np.float32) if rows else np.zeros((0, dim), np.float32)
    key_arr = (
        np.frombuffer(b"".join(keys), dtype=np.uint8).reshape(-1, 32)
        if keys
        else np.zeros((0, 32), np.uint8)
    )
    directory.mkdir(parents=True, exist_ok=True)
    gen = f"{time.time_ns():x}"
    mname, kname = f"vectors-{gen}.npy", f"vector_keys-{gen}.npy"
    np.save(directory / mname, matrix)
    np.save(directory / kname, key_arr)
    pointer = _pointer(directory)
    tmp = pointer.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(
            {"model": model, "dim": dim, "count": len(keys), "matrix": mname, "keys": kname}
        ),
        encoding="utf-8",
    )
    tmp.replace(pointer)
    for pattern in ("vectors-*.npy", "vector_keys-*.npy", "vector_ids-*.npy"):
        for old in directory.glob(pattern):
            if old.name not in (mname, kname):
                with contextlib.suppress(OSError):  # still mapped by a reader: retry next build
                    old.unlink()
    return len(keys)


def load_vector_index(directory: Path) -> VectorIndex | None:
    pointer = _pointer(directory)
    if not pointer.exists():
        return None
    meta = json.loads(pointer.read_text(encoding="utf-8"))
    if "keys" not in meta:  # index from an older layout: treat as absent until rebuilt
        return None
    matrix = np.load(directory / meta["matrix"], mmap_mode="r")
    keys = np.load(directory / meta["keys"])
    return VectorIndex(matrix=matrix, keys=keys, model=str(meta["model"]))
