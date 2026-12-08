"""ONNX cross-encoder reranker (ADR-003): scores (query, passage) pairs jointly."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import numpy.typing as npt

from devopsllm.embeddings.catalog import RerankerModelSpec
from devopsllm.embeddings.onnx import fetch_model_file


class OnnxReranker:
    def __init__(
        self,
        spec: RerankerModelSpec,
        models_dir: Path,
        threads: int | None = None,
        batch_size: int = 8,
    ) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.spec = spec
        self.batch_size = batch_size
        model_path = fetch_model_file(spec, spec.onnx, models_dir)
        tok_path = fetch_model_file(spec, spec.tokenizer, models_dir)
        self.tokenizer = Tokenizer.from_file(str(tok_path))
        self.tokenizer.enable_truncation(max_length=spec.max_tokens)
        self.tokenizer.no_padding()
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads or max(1, (os.cpu_count() or 2))
        so.inter_op_num_threads = 1
        so.enable_cpu_mem_arena = False
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(
            str(model_path), sess_options=so, providers=["CPUExecutionProvider"]
        )
        self._inputs = {i.name for i in self.session.get_inputs()}

    @property
    def model_key(self) -> str:
        return f"{self.spec.id}@{self.spec.revision[:12]}"

    def score(self, query: str, passages: list[str]) -> npt.NDArray[np.float32]:
        """Relevance logits (higher = more relevant), aligned with `passages`."""
        out = np.zeros(len(passages), dtype=np.float32)
        order = sorted(range(len(passages)), key=lambda i: len(passages[i]))
        for start in range(0, len(order), self.batch_size):
            idx = order[start : start + self.batch_size]
            encs = self.tokenizer.encode_batch([(query, passages[i]) for i in idx])
            width = max(len(e.ids) for e in encs)
            ids = np.zeros((len(encs), width), dtype=np.int64)
            mask = np.zeros_like(ids)
            types = np.zeros_like(ids)
            for r, e in enumerate(encs):
                n = len(e.ids)
                ids[r, :n] = e.ids
                mask[r, :n] = 1
                types[r, :n] = e.type_ids
            feeds = {"input_ids": ids, "attention_mask": mask, "token_type_ids": types}
            logits = self.session.run(None, {k: v for k, v in feeds.items() if k in self._inputs})
            out[idx] = np.asarray(logits[0], dtype=np.float32).reshape(-1)
        return out
