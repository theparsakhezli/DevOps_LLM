"""Build a Retriever from the local knowledge base."""

from __future__ import annotations

import sqlite3

from devopsllm.core.config import Settings
from devopsllm.embeddings.catalog import DEFAULT_RERANKER_MODEL, EMBEDDING_MODELS, RERANKER_MODELS
from devopsllm.retrieval.retriever import RetrievalConfig, Retriever
from devopsllm.store.vectors import load_vector_index


class KnowledgeBaseMissing(RuntimeError):
    pass


def build_retriever(
    settings: Settings,
    *,
    rerank: bool = False,  # MiniLM cross-encoder hurt retrieval-v0 and costs ~3 s (Phase 2)
    threads: int | None = None,
    cfg: RetrievalConfig | None = None,
) -> Retriever:
    if not settings.db_path.exists():
        raise KnowledgeBaseMissing("no knowledge base yet — run `devopsllm ingest`")
    # check_same_thread=False: the API shares this read-only connection across request
    # threads; Retriever serialises access with a lock.
    conn = sqlite3.connect(
        f"file:{settings.db_path.as_posix()}?mode=ro", uri=True, check_same_thread=False
    )
    row = conn.execute("SELECT value FROM meta WHERE key='embedding_model'").fetchone()
    index = load_vector_index(settings.vectors_dir)
    embedder = None
    if row and index is not None:
        model_id = str(row[0]).split("@", 1)[0]
        if model_id in EMBEDDING_MODELS and index.model == row[0]:
            from devopsllm.embeddings.onnx import OnnxEmbedder

            embedder = OnnxEmbedder(
                EMBEDDING_MODELS[model_id], settings.models_dir, threads=threads
            )
    reranker = None
    if rerank:
        from devopsllm.embeddings.rerank import OnnxReranker

        reranker = OnnxReranker(
            RERANKER_MODELS[DEFAULT_RERANKER_MODEL], settings.models_dir, threads=threads
        )
    return Retriever(conn, index if embedder else None, embedder, reranker, cfg)
