"""Hybrid retriever (ADR-005): BM25 (prose) ∥ BM25 (identifiers) ∥ dense → RRF → rerank.

Only canonical chunks (dup_of IS NULL) are returned. Every hit records its rank in each
list so `devopsllm search --explain` can show why it was retrieved.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import ClassVar, Protocol

import numpy as np
import numpy.typing as npt

from devopsllm.retrieval.query import QueryAnalysis, analyze
from devopsllm.store.vectors import VectorIndex


class QueryEmbedder(Protocol):
    def embed_query(self, text: str) -> npt.NDArray[np.float32]: ...


class Reranker(Protocol):
    def score(self, query: str, passages: list[str]) -> npt.NDArray[np.float32]: ...


@dataclass
class Filters:
    software: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    version: str | None = None

    def sql(self) -> tuple[str, list[str]]:
        clauses, args = [], []
        if self.software:
            clauses.append(f"d.software IN ({','.join('?' * len(self.software))})")
            args += list(self.software)
        if self.sources:
            clauses.append(f"d.source_id IN ({','.join('?' * len(self.sources))})")
            args += list(self.sources)
        if self.version:
            clauses.append("d.version = ?")
            args.append(self.version)
        return (" AND " + " AND ".join(clauses)) if clauses else "", args


@dataclass
class RetrievalConfig:
    k_lexical: int = 50
    k_dense: int = 50
    rrf_k: int = 60
    # Weights chosen on DevOpsBench retrieval-v0 (PHASE_2_REPORT.md): dense carries most of the
    # signal; BM25 lists add exact-identifier recall at half weight.
    w_lexical: float = 0.5
    w_ident: float = 0.5
    w_dense: float = 1.0
    # small measured gain (+0.012 MRR ≈ one question on retrieval-v0): within noise, harmless
    software_boost: float = 0.2
    rerank_top: int = 25  # the latency knob: cross-encoder cost is linear in this
    rerank_chars: int = 0  # >0: truncate passages before reranking (~4 chars per token)
    use_lexical: bool = True
    use_ident: bool = True
    use_dense: bool = True


@dataclass
class Hit:
    chunk_rowid: int
    chunk_id: str
    doc_id: str
    source_id: str
    software: str
    version: str
    title: str
    url: str
    heading_path: str
    context_header: str
    text: str
    commands: list[str]
    chunk_type: str
    has_warning: bool
    score: float = 0.0
    ranks: dict[str, int] = field(default_factory=dict)  # lexical / ident / dense / fused / rerank


@dataclass
class SearchResult:
    query: QueryAnalysis
    hits: list[Hit]
    timings_ms: dict[str, float]
    reranked: bool


def _fts_or(terms: Sequence[str]) -> str:
    return " OR ".join('"' + t.replace('"', '""') + '"' for t in terms)


class Retriever:
    def __init__(
        self,
        conn: sqlite3.Connection,
        index: VectorIndex | None,
        embedder: QueryEmbedder | None,
        reranker: Reranker | None = None,
        cfg: RetrievalConfig | None = None,
    ) -> None:
        self.conn = conn
        self.conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self.index = index
        self.embedder = embedder
        self.reranker = reranker
        self.cfg = cfg or RetrievalConfig()

    # ------------------------------------------------------------------ lists

    # SQL note (bandit B608): queries in this class interpolate only these internal table
    # names, fixed bm25 weight strings and "?" placeholder lists. All user-derived values
    # (search terms, filters, keys) are bound parameters.
    _FTS_TABLES: ClassVar[dict[str, str]] = {"chunks_fts": ", 2.0, 1.0", "chunks_fts_ident": ""}

    def _lexical(self, table: str, terms: Sequence[str], k: int, flt: Filters) -> list[int]:
        if not terms:
            return []
        weights = self._FTS_TABLES[table]  # KeyError for anything but the two FTS tables
        fsql, fargs = flt.sql()
        rows = self.conn.execute(
            f"""SELECT f.rowid FROM {table} f
                JOIN chunks c ON c.id = f.rowid JOIN documents d ON d.doc_id = c.doc_id
                WHERE {table} MATCH ? AND c.dup_of IS NULL{fsql}
                ORDER BY bm25({table}{weights}) LIMIT ?""",  # noqa: S608  # nosec B608
            (_fts_or(terms), *fargs, k),
        ).fetchall()
        return [int(r[0]) for r in rows]

    def _dense(self, query: str, k: int, flt: Filters) -> list[int]:
        if self.index is None or self.embedder is None or len(self.index) == 0:
            return []
        mask = None
        fsql, fargs = flt.sql()
        if fsql:
            keys = {
                str(r[0])
                for r in self.conn.execute(
                    f"""SELECT c.embed_key FROM chunks c JOIN documents d ON d.doc_id=c.doc_id
                        WHERE c.dup_of IS NULL{fsql}""",  # noqa: S608  # nosec B608
                    fargs,
                )
            }
            mask = self.index.mask_for(keys)
        hits = self.index.search(self.embedder.embed_query(query), k=k, mask=mask)
        if not hits:
            return []
        order = {key: i for i, (key, _) in enumerate(hits)}
        rows = self.conn.execute(
            f"""SELECT c.id, c.embed_key FROM chunks c JOIN documents d ON d.doc_id=c.doc_id
                WHERE c.dup_of IS NULL AND c.embed_key IN ({",".join("?" * len(order))}){fsql}""",  # noqa: S608  # nosec B608
            (*order, *fargs),
        ).fetchall()
        rows.sort(key=lambda r: order[str(r["embed_key"])])
        return [int(r["id"]) for r in rows]

    # ------------------------------------------------------------------ main

    def search(
        self, query: str, k: int = 10, filters: Filters | None = None, rerank: bool = True
    ) -> SearchResult:
        # The API serves requests on several threads; the SQLite connection and the ONNX
        # sessions are shared, so searches (milliseconds each) are serialised.
        with self._lock:
            return self._search(query, k, filters, rerank)

    def _search(self, query: str, k: int, filters: Filters | None, rerank: bool) -> SearchResult:
        cfg = self.cfg
        flt = filters or Filters()
        t: dict[str, float] = {}
        t0 = time.perf_counter()
        qa = analyze(query)

        lists: dict[str, list[int]] = {}
        t1 = time.perf_counter()
        if cfg.use_lexical:
            lists["lexical"] = self._lexical("chunks_fts", qa.terms, cfg.k_lexical, flt)
        ident_terms = qa.identifiers + qa.quoted
        if cfg.use_ident:
            lists["ident"] = self._lexical("chunks_fts_ident", ident_terms, cfg.k_lexical, flt)
        t["lexical"] = (time.perf_counter() - t1) * 1000
        t1 = time.perf_counter()
        if cfg.use_dense:
            lists["dense"] = self._dense(query, cfg.k_dense, flt)
        t["dense"] = (time.perf_counter() - t1) * 1000

        weights = {"lexical": cfg.w_lexical, "ident": cfg.w_ident, "dense": cfg.w_dense}
        fused: dict[int, float] = {}
        ranks: dict[int, dict[str, int]] = {}
        for name, ids in lists.items():
            for rank, cid in enumerate(ids, 1):
                fused[cid] = fused.get(cid, 0.0) + weights[name] / (cfg.rrf_k + rank)
                ranks.setdefault(cid, {})[name] = rank
        if not fused:
            t["total"] = (time.perf_counter() - t0) * 1000
            return SearchResult(qa, [], t, False)

        candidates = self._load(list(fused))
        if qa.software:
            bonus = cfg.software_boost / (cfg.rrf_k + 1)
            for cid, h in candidates.items():
                if h.software in qa.software:
                    fused[cid] += bonus
        ordered = sorted(fused, key=lambda c: -fused[c])
        for i, cid in enumerate(ordered, 1):
            ranks[cid]["fused"] = i
            candidates[cid].score = fused[cid]

        reranked = False
        pool = ordered[: max(k, cfg.rerank_top)]
        if rerank and self.reranker is not None:
            t1 = time.perf_counter()
            passages = [f"{candidates[c].context_header}\n{candidates[c].text}" for c in pool]
            if cfg.rerank_chars > 0:
                passages = [p[: cfg.rerank_chars] for p in passages]
            scores = self.reranker.score(query, passages)
            t["rerank"] = (time.perf_counter() - t1) * 1000
            order = np.argsort(-scores)
            pool = [pool[int(i)] for i in order]
            for i, cid in enumerate(pool, 1):
                ranks[cid]["rerank"] = i
                candidates[cid].score = float(scores[order[i - 1]])
            reranked = True
        hits = []
        for cid in pool[:k]:
            h = candidates[cid]
            h.ranks = ranks[cid]
            hits.append(h)
        t["total"] = (time.perf_counter() - t0) * 1000
        return SearchResult(qa, hits, t, reranked)

    def _load(self, ids: list[int]) -> dict[int, Hit]:
        out: dict[int, Hit] = {}
        for start in range(0, len(ids), 500):
            part = ids[start : start + 500]
            rows = self.conn.execute(
                f"""SELECT c.id, c.chunk_id, c.doc_id, c.heading_path, c.context_header, c.text,
                           c.commands_json, c.chunk_type, c.has_warning, d.source_id, d.software,
                           d.version, d.title, d.url
                    FROM chunks c JOIN documents d ON d.doc_id = c.doc_id
                    WHERE c.id IN ({",".join("?" * len(part))})""",  # noqa: S608  # nosec B608
                part,
            ).fetchall()
            for r in rows:
                out[int(r["id"])] = Hit(
                    chunk_rowid=int(r["id"]),
                    chunk_id=r["chunk_id"],
                    doc_id=r["doc_id"],
                    source_id=r["source_id"],
                    software=r["software"],
                    version=r["version"],
                    title=r["title"],
                    url=r["url"],
                    heading_path=r["heading_path"],
                    context_header=r["context_header"],
                    text=r["text"],
                    commands=json.loads(r["commands_json"]),
                    chunk_type=r["chunk_type"],
                    has_warning=bool(r["has_warning"]),
                )
        return out
