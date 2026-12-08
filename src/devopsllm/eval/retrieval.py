"""DevOpsBench retrieval evaluation.

Relevance is judged at document level: a question is answered at rank r if the r-th hit
belongs to any document matching one of its gold doc-id globs. Document-level gold stays
valid when chunking changes, which chunk-level gold would not.
"""

from __future__ import annotations

import fnmatch
import json
from collections import defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from devopsllm.retrieval.retriever import Retriever


@dataclass(frozen=True)
class Question:
    id: str
    category: str
    query: str
    gold: tuple[str, ...]


def load_dataset(path: Path) -> list[Question]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            out.append(Question(d["id"], d["category"], d["query"], tuple(d["gold"])))
    return out


@dataclass
class ConfigResult:
    name: str
    first_rank: dict[str, int | None] = field(default_factory=dict)  # qid -> rank or None
    latency_ms: list[float] = field(default_factory=list)
    rerank_ms: list[float] = field(default_factory=list)

    def hit_at(self, k: int, qids: list[str] | None = None) -> float:
        ids = qids or list(self.first_rank)
        hits = sum(1 for q in ids if (r := self.first_rank[q]) is not None and r <= k)
        return hits / len(ids) if ids else 0.0

    def mrr(self, qids: list[str] | None = None) -> float:
        ids = qids or list(self.first_rank)
        tot = sum(1.0 / r for q in ids if (r := self.first_rank[q]) is not None)
        return tot / len(ids) if ids else 0.0

    def p(self, pct: float, values: list[float] | None = None) -> float:
        vals = sorted(values if values is not None else self.latency_ms)
        if not vals:
            return 0.0
        return vals[min(len(vals) - 1, round(pct / 100 * (len(vals) - 1)))]


CONFIGS: dict[str, tuple[dict[str, Any], bool]] = {
    # name: (RetrievalConfig overrides, rerank)
    "bm25": ({"use_dense": False}, False),
    "dense": ({"use_lexical": False, "use_ident": False}, False),
    "hybrid": ({}, False),
    "hybrid+rerank": ({}, True),
    "hybrid+rerank-short": ({"rerank_chars": 1000}, True),
}


def run(
    retriever: Retriever, questions: list[Question], configs: list[str], k: int = 10
) -> list[ConfigResult]:
    base = retriever.cfg
    results = []
    for name in configs:
        overrides, rerank = CONFIGS[name]
        retriever.cfg = replace(base, **overrides)
        res = ConfigResult(name)
        for q in questions:
            sr = retriever.search(q.query, k=k, rerank=rerank)
            res.latency_ms.append(sr.timings_ms["total"])
            if "rerank" in sr.timings_ms:
                res.rerank_ms.append(sr.timings_ms["rerank"])
            rank = next(
                (
                    i
                    for i, h in enumerate(sr.hits, 1)
                    if any(fnmatch.fnmatchcase(h.doc_id, g) for g in q.gold)
                ),
                None,
            )
            res.first_rank[q.id] = rank
        results.append(res)
    retriever.cfg = base
    return results


def report_markdown(results: list[ConfigResult], questions: list[Question], title: str) -> str:
    lines = [
        f"# {title}",
        "",
        f"{len(questions)} questions · document-level relevance",
        "",
        "| config | hit@1 | hit@5 | hit@10 | MRR@10 | p50 ms | p95 ms |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r.name} | {r.hit_at(1):.2f} | {r.hit_at(5):.2f} | {r.hit_at(10):.2f} | "
            f"{r.mrr():.3f} | {r.p(50):.0f} | {r.p(95):.0f} |"
        )
    rr = [r for r in results if r.rerank_ms]
    if rr:
        lines += [
            "",
            "Reranker latency (25 candidates): "
            + ", ".join(
                f"{r.name} p50 {r.p(50, r.rerank_ms):.0f} ms / p95 {r.p(95, r.rerank_ms):.0f} ms"
                for r in rr
            ),
        ]
    by_cat: dict[str, list[str]] = defaultdict(list)
    for q in questions:
        by_cat[q.category].append(q.id)
    lines += [
        "",
        "## hit@5 by category",
        "",
        "| category | n | " + " | ".join(r.name for r in results) + " |",
        "|---|---|" + "---|" * len(results),
    ]
    for cat, ids in sorted(by_cat.items()):
        lines.append(
            f"| {cat} | {len(ids)} | "
            + " | ".join(f"{r.hit_at(5, ids):.2f}" for r in results)
            + " |"
        )
    best = max(results, key=lambda r: r.mrr())
    misses = [q for q in questions if best.first_rank[q.id] is None]
    if misses:
        lines += ["", f"## Misses at k=10 ({best.name})", ""]
        lines += [f"- `{q.id}` {q.query}" for q in misses]
    lines.append("")
    return "\n".join(lines)
