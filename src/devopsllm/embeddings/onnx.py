"""ONNX Runtime embedder — no PyTorch at runtime (ADR-003)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Protocol

import numpy as np
import numpy.typing as npt

from devopsllm.core.config import is_offline
from devopsllm.embeddings.catalog import EmbeddingModelSpec, ModelFile, RerankerModelSpec

F32 = npt.NDArray[np.float32]


class Embedder(Protocol):
    @property
    def model_key(self) -> str: ...
    @property
    def dim(self) -> int: ...
    def embed_documents(self, texts: list[str]) -> F32: ...
    def embed_query(self, text: str) -> F32: ...


class ModelIntegrityError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch_model_file(
    spec: EmbeddingModelSpec | RerankerModelSpec, f: ModelFile, models_dir: Path
) -> Path:
    """Download (or reuse) one pinned file and verify its sha256."""
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from huggingface_hub import hf_hub_download

    local = hf_hub_download(
        repo_id=spec.repo,
        filename=f.path,
        revision=spec.revision,
        cache_dir=str(models_dir / "hf"),
        local_files_only=is_offline(),
    )
    path = Path(local)
    actual = _sha256(path)
    if actual != f.sha256:
        raise ModelIntegrityError(
            f"{spec.repo}/{f.path}: sha256 {actual} does not match pinned {f.sha256}"
        )
    return path


class OnnxEmbedder:
    def __init__(
        self,
        spec: EmbeddingModelSpec,
        models_dir: Path,
        threads: int | None = None,
        batch_size: int = 8,
    ) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.spec = spec
        self.batch_size = batch_size
        onnx_path = fetch_model_file(spec, spec.onnx, models_dir)
        if spec.onnx_data is not None:
            fetch_model_file(spec, spec.onnx_data, models_dir)  # must sit next to model.onnx
        tok_path = fetch_model_file(spec, spec.tokenizer, models_dir)

        self.tokenizer = Tokenizer.from_file(str(tok_path))
        self.tokenizer.enable_truncation(max_length=spec.max_tokens)
        self.tokenizer.no_padding()

        so = ort.SessionOptions()
        so.intra_op_num_threads = threads or max(1, (os.cpu_count() or 2))
        so.inter_op_num_threads = 1
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        # The CPU arena keeps peak activation memory forever: measured 2.2 GB RSS at batch 32
        # vs ~290 MB with batch 8 and no arena, at ~15% throughput cost (Phase 1 benchmark).
        so.enable_cpu_mem_arena = False
        self.session = ort.InferenceSession(
            str(onnx_path), sess_options=so, providers=["CPUExecutionProvider"]
        )
        self._input_names = {i.name for i in self.session.get_inputs()}
        pad_id = self.tokenizer.token_to_id("[PAD]")
        if pad_id is None:
            pad_id = self.tokenizer.token_to_id("<pad>")
        self._pad_id = int(pad_id) if pad_id is not None else 0

    @property
    def model_key(self) -> str:
        return self.spec.model_key

    @property
    def dim(self) -> int:
        return self.spec.dim

    def count_tokens(self, text: str) -> int:
        return len(self.tokenizer.encode(text).ids)

    def _run(self, texts: list[str]) -> F32:
        encs = self.tokenizer.encode_batch(texts)
        max_len = max(len(e.ids) for e in encs)
        ids = np.full((len(encs), max_len), self._pad_id, dtype=np.int64)
        mask = np.zeros((len(encs), max_len), dtype=np.int64)
        for i, e in enumerate(encs):
            ids[i, : len(e.ids)] = e.ids
            mask[i, : len(e.ids)] = 1
        feeds: dict[str, npt.NDArray[np.int64]] = {"input_ids": ids, "attention_mask": mask}
        if "token_type_ids" in self._input_names:
            feeds["token_type_ids"] = np.zeros_like(ids)
        feeds = {k: v for k, v in feeds.items() if k in self._input_names}
        hidden: F32 = np.asarray(self.session.run(None, feeds)[0], dtype=np.float32)  # (b,seq,d)
        if self.spec.pooling == "cls":
            pooled = hidden[:, 0, :]
        else:
            m = mask[..., None].astype(np.float32)
            pooled = (hidden * m).sum(axis=1) / np.clip(m.sum(axis=1), 1e-9, None)
        pooled = pooled.astype(np.float32)
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        result: F32 = (pooled / np.clip(norms, 1e-12, None)).astype(np.float32)
        return result

    def embed_documents(self, texts: list[str]) -> F32:
        if not texts:
            return np.zeros((0, self.dim), np.float32)
        # sort by length to minimise padding, then restore order
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        out = np.zeros((len(texts), self.dim), np.float32)
        for start in range(0, len(order), self.batch_size):
            idx = order[start : start + self.batch_size]
            out[idx] = self._run([texts[i] for i in idx])
        return out

    def embed_query(self, text: str) -> F32:
        vec: F32 = self._run([self.spec.query_prefix + text])[0]
        return vec
