"""Pinned embedding/reranker model catalog (ADR-003).

Every file is pinned by repository revision AND sha256; downloads that do not match are
rejected. Licences are checked against the *upstream* model card, not the ONNX mirror.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelFile:
    path: str
    sha256: str


@dataclass(frozen=True)
class EmbeddingModelSpec:
    id: str
    repo: str
    revision: str
    onnx: ModelFile
    onnx_data: ModelFile | None
    tokenizer: ModelFile
    dim: int
    max_tokens: int
    pooling: str  # "cls" | "mean"
    query_prefix: str
    license_spdx: str
    upstream: str

    @property
    def model_key(self) -> str:
        """Identity recorded with every cached vector; changing it forces re-embedding."""
        return f"{self.id}@{self.revision[:12]}"


EMBEDDING_MODELS: dict[str, EmbeddingModelSpec] = {
    "granite-small-r2": EmbeddingModelSpec(
        id="granite-small-r2",
        repo="onnx-community/granite-embedding-small-english-r2-ONNX",
        revision="1dc7835ba0cb9c76a3618d0bf0c427c97671b3c8",
        onnx=ModelFile(
            "onnx/model.onnx", "cddb145cd1147ec24a3908b2ca2602b98b20a3d198365cff270b7cb26c98179e"
        ),
        onnx_data=ModelFile(
            "onnx/model.onnx_data",
            "86a3a705d4598615894d89540ea71a3d9bbdb17a315e79edcd5dfc737222834b",
        ),
        tokenizer=ModelFile(
            "tokenizer.json", "feeb83348dcb033bc6b9d2e1f7906ca9eb2d122845000c9416d894d7c2927149"
        ),
        dim=384,
        max_tokens=1024,
        pooling="cls",
        query_prefix="",
        license_spdx="Apache-2.0",
        upstream="ibm-granite/granite-embedding-small-english-r2",
    ),
    "bge-small-en-v1.5": EmbeddingModelSpec(
        id="bge-small-en-v1.5",
        repo="Xenova/bge-small-en-v1.5",
        revision="ea104dacec62c0de699686887e3f920caeb4f3e3",
        onnx=ModelFile(
            "onnx/model.onnx", "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35"
        ),
        onnx_data=None,
        tokenizer=ModelFile(
            "tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"
        ),
        dim=384,
        max_tokens=512,
        pooling="cls",
        query_prefix="Represent this sentence for searching relevant passages: ",
        license_spdx="MIT",
        upstream="BAAI/bge-small-en-v1.5",
    ),
}

DEFAULT_EMBEDDING_MODEL = "granite-small-r2"


@dataclass(frozen=True)
class RerankerModelSpec:
    id: str
    repo: str
    revision: str
    onnx: ModelFile
    tokenizer: ModelFile
    max_tokens: int
    license_spdx: str


RERANKER_MODELS: dict[str, RerankerModelSpec] = {
    "minilm-l6": RerankerModelSpec(
        id="minilm-l6",
        repo="cross-encoder/ms-marco-MiniLM-L6-v2",
        revision="233902d25c440f23af6f7d6e94d2946bac0bee0a",
        onnx=ModelFile(
            "onnx/model.onnx", "5d3e70fd0c9ff14b9b5169a51e957b7a9c74897afd0a35ce4bd318150c1d4d4a"
        ),
        tokenizer=ModelFile(
            "tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"
        ),
        max_tokens=512,
        license_spdx="Apache-2.0",
    ),
}

DEFAULT_RERANKER_MODEL = "minilm-l6"
