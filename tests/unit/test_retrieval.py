from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pytest

from devopsllm.core.types import Chunk, ChunkType, DocumentRecord, LicenseInfo, sha256_text
from devopsllm.eval.retrieval import ConfigResult, Question, run
from devopsllm.retrieval.query import analyze
from devopsllm.retrieval.retriever import Filters, RetrievalConfig, Retriever
from devopsllm.security.sanitize import for_terminal
from devopsllm.store.db import KnowledgeStore
from devopsllm.store.vectors import build_vector_index, load_vector_index
from tests.conftest import FakeEmbedder

LIC = LicenseInfo(spdx="MIT", attribution="t", redistributable=True)

DOCS = {
    # doc_id: (software, title, text, commands)
    "t:lsof": (
        "cli",
        "lsof",
        "List open files and the processes using a network port.\n\n```sh\nlsof -i :8080\n```",
        ["lsof -i :8080"],
    ),
    "t:ss": (
        "cli",
        "ss",
        "Investigate sockets: show listening TCP sockets with process names.\n\n"
        "```sh\nss -lntp\n```",
        ["ss -lntp"],
    ),
    "k:debug": (
        "kubernetes",
        "Debug Pods",
        "A pod in CrashLoopBackOff restarts repeatedly. Check `kubectl describe pod` and the logs.",
        ["kubectl describe pod x"],
    ),
    "n:proxy": (
        "nginx",
        "proxy_pass",
        "The `proxy_pass` directive sets the address of a proxied server for a location.",
        [],
    ),
    "d:restart": (
        "docker",
        "Restart policies",
        "Use --restart unless-stopped so a container restarts automatically.",
        ["docker run --restart unless-stopped nginx"],
    ),
}


class FakeReranker:
    """Prefers passages that contain the literal word 'sockets'."""

    def score(self, query: str, passages: list[str]) -> np.ndarray:
        return np.array([5.0 if "sockets" in p else 0.0 for p in passages], dtype=np.float32)


@pytest.fixture
def kb(tmp_path: Path) -> tuple[sqlite3.Connection, FakeEmbedder, Path]:
    emb = FakeEmbedder(dim=128)
    s = KnowledgeStore(tmp_path / "k.db")
    with s.transaction():
        s.upsert_source("src", "Src", "r", "2026-12-08T00:00:00+00:00", LIC, False)
        for doc_id, (software, title, text, cmds) in DOCS.items():
            header = f"Src › {title} ({software})"
            chunk = Chunk(
                chunk_id=f"{doc_id}#0",
                doc_id=doc_id,
                ordinal=0,
                heading_path=[title],
                context_header=header,
                text=text,
                chunk_type=ChunkType.PROSE,
                commands=cmds,
                code_langs=[],
                has_warning=False,
                requires_root=False,
                token_count=20,
            )
            key = sha256_text(f"{emb.model_key}\n{header}\n\n{text}")
            s.replace_document(
                DocumentRecord(
                    doc_id=doc_id,
                    source_id="src",
                    path=doc_id,
                    title=title,
                    url=f"https://e.org/{doc_id}",
                    software=software,
                    version="latest",
                    category="c",
                    content_hash="h",
                ),
                [chunk],
                [key],
                [b""],
            )
            s.put_embeddings(
                emb.model_key,
                [(key, emb.embed_documents([chunk.index_text])[0].astype("<f4").tobytes())],
                emb.dim,
            )
    build_vector_index(s, tmp_path, emb.model_key, emb.dim)
    s.close()
    return sqlite3.connect(tmp_path / "k.db", check_same_thread=False), emb, tmp_path


def _retriever(kb, reranker=None, **cfg) -> Retriever:  # type: ignore[no-untyped-def]
    conn, emb, path = kb
    return Retriever(conn, load_vector_index(path), emb, reranker, RetrievalConfig(**cfg))


def test_analyze() -> None:
    qa = analyze('kubectl pod stuck in CrashLoopBackOff "back-off restarting"')
    assert qa.query_class == "troubleshooting"
    assert "kubernetes" in qa.software
    assert "CrashLoopBackOff" in qa.identifiers
    assert qa.quoted == ["back-off restarting"]
    assert "in" not in qa.terms and "stuck" in qa.terms
    assert analyze("use proxy_pass with --force").identifiers == ["proxy_pass", "--force"]
    assert analyze("disable root login over ssh").software == ["openssh"]


def test_hybrid_finds_by_meaning_and_by_identifier(kb) -> None:  # type: ignore[no-untyped-def]
    r = _retriever(kb)
    res = r.search("which process uses network port 8080", k=3, rerank=False)
    assert res.hits[0].doc_id == "t:lsof"
    assert set(res.hits[0].ranks) >= {"lexical", "fused"}
    res = r.search("proxy_pass", k=1, rerank=False)
    assert res.hits[0].doc_id == "n:proxy" and "ident" in res.hits[0].ranks


def test_each_list_can_be_disabled(kb) -> None:  # type: ignore[no-untyped-def]
    res = _retriever(kb, use_dense=False).search("open files port", k=5, rerank=False)
    assert all("dense" not in h.ranks for h in res.hits)
    res = _retriever(kb, use_lexical=False, use_ident=False).search("port", k=5, rerank=False)
    assert res.hits and all(set(h.ranks) <= {"dense", "fused"} for h in res.hits)


def test_filters(kb) -> None:  # type: ignore[no-untyped-def]
    r = _retriever(kb)
    res = r.search("restarts", k=5, filters=Filters(software=("docker",)), rerank=False)
    assert [h.doc_id for h in res.hits] == ["d:restart"]


def test_reranker_reorders(kb) -> None:  # type: ignore[no-untyped-def]
    r = _retriever(kb, reranker=FakeReranker())
    res = r.search("which process uses network port 8080", k=2)
    assert res.reranked and res.hits[0].doc_id == "t:ss" and res.hits[0].ranks["rerank"] == 1


def test_stale_index_never_returns_wrong_chunk(kb) -> None:  # type: ignore[no-untyped-def]
    conn = kb[0]
    # simulate a re-chunk after the index was built: lsof text changes, row ids shift
    conn.execute(
        "UPDATE chunks SET embed_key='0'||substr(embed_key,2), text='changed' WHERE doc_id='t:lsof'"
    )
    conn.commit()
    res = _retriever(kb, use_lexical=False, use_ident=False).search(
        "network port", k=5, rerank=False
    )
    assert "t:lsof" not in [h.doc_id for h in res.hits]  # missing, not mismatched


def test_metrics() -> None:
    r = ConfigResult("x", first_rank={"a": 1, "b": 3, "c": None, "d": 12})
    assert r.hit_at(1) == 0.25 and r.hit_at(5) == 0.5
    assert abs(r.mrr() - (1 + 1 / 3 + 1 / 12) / 4) < 1e-9


def test_eval_run(kb) -> None:  # type: ignore[no-untyped-def]
    qs = [
        Question("q1", "linux", "which process uses network port 8080", ("t:lsof", "t:ss")),
        Question("q2", "k8s", "pod CrashLoopBackOff", ("k:*",)),
    ]
    results = run(_retriever(kb), qs, ["bm25", "dense", "hybrid"])
    assert [r.name for r in results] == ["bm25", "dense", "hybrid"]
    assert results[-1].hit_at(1) == 1.0


def test_sanitize_terminal() -> None:
    evil = "ok\x1b]8;;https://evil\x07click\x1b]8;;\x07 \x1b[31mred\x1b[0m\u202egnp.exe\x07"
    assert for_terminal(evil) == "okclick redgnp.exe"
    assert for_terminal("line1\n\tline2") == "line1\n\tline2"
