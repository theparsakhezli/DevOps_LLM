# DevOps LLM — Phase 2 Report: Retrieval

Date: 2026-12-08 · Status: **Phase 2 exit criterion met, with a caveat (§2).** Phase 3 (local LLM answers) not started.

All numbers below were measured on a 12-core x86-64 Windows workstation running Python 3.14 and onnxruntime 1.32, against the full index: 12 sources, 36,544 chunks, 33,926 vectors.

## 1. Summary

`devopsllm search` returns the right official document for most DevOps questions in about 70 ms, with no LLM involved. It combines two BM25 lists over SQLite FTS5 (prose, and code identifiers such as `--force` and `proxy_pass`) with exact dense search, fused with reciprocal rank fusion. On an 85-question benchmark, a correct document is in the **top 5 for 95%** and the **top 10 for 96%** of questions.

Two planned components were measured and dropped as defaults:

- **The MiniLM cross-encoder reranker** made results worse and took ~3 s per query.
- **Equal-weight fusion** was no better than dense search alone.

## 2. Exit criterion: hybrid beats BM25-only and dense-only on recall@10, p95 under 500 ms

DevOpsBench retrieval-v0: 85 questions across 10 categories, relevance judged at document level ([dataset](evaluation/dataset/retrieval-v0.jsonl), [report](evaluation/reports/retrieval-v0-tuned.md)).

| config | hit@1 | hit@5 | hit@10 | MRR@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|
| BM25 (prose + identifiers) | 0.49 | 0.80 | 0.87 | 0.616 | 43 | 85 |
| dense (granite-small-r2) | 0.65 | 0.92 | 0.95 | 0.758 | 15 | 32 |
| **hybrid (default)** | **0.66** | **0.95** | **0.96** | **0.778** | 73 | 130 |
| hybrid (equal weights) + MiniLM rerank | 0.61 | 0.89 | 0.95 | 0.730 | 3,039 | 4,112 |

- **Met.** Hybrid is best on every metric, and p95 is 130 ms against the 500 ms target. The cross-encoder figures are from the [baseline run](evaluation/reports/retrieval-v0-baseline.md).
- **Caveat.** The fusion weights (dense 1.0, BM25 lists 0.5) were chosen on the same 85 questions. One question moves a metric by ≈ 0.012, and the hybrid-over-dense margin is ~3 questions at hit@5. A held-out question set is needed to confirm it ([ADR-005](docs/adr/ADR-005-hybrid-retrieval.md) amendments).

## 3. What was built

| Component | Notes |
|---|---|
| Query analysis (`retrieval/query.py`) | Rules only, no LLM: query class, software hints, identifiers (flags, snake_case, dotted names, CamelCase), quoted strings, stopword-filtered terms |
| Retriever (`retrieval/retriever.py`) | FTS5 BM25 over prose (title column weighted ×2) and over identifiers; exact dense search; metadata filters (software, source, version) applied to all lists; RRF; optional cross-encoder; per-list ranks recorded on every hit |
| Vector index rework | Rows keyed by content hash (`embed_key`), no longer by chunk row id, so an index built before a re-chunk can be *incomplete* but never points at the wrong text (the bug found in the demo). Regression test included. |
| `devopsllm search` | `--k`, `--software`, `--source`, `--version`, `--explain` (per-list ranks and timings), `--json`, opt-in `--rerank`. Output passes through a terminal sanitiser that strips ANSI/OSC escapes, control characters and bidi/zero-width characters (threat T13). |
| `devopsllm eval-retrieval` | Runs DevOpsBench across configs and writes a Markdown report |
| Reranker runtime (`embeddings/rerank.py`) | Pinned ONNX MiniLM-L6 cross-encoder (Apache-2.0); off by default |
| Tests | 102 pass, 1 skipped on Windows (symlinks): retrieval lists, fusion, filters, reranker ordering, the stale-index guarantee, metrics and the sanitiser. ruff, mypy `--strict` and bandit are clean. |

## 4. Fixes carried in from the Phase 1 demo

| Issue | Fix |
|---|---|
| Vector index referenced chunk row ids, which go stale after re-chunking | content-hash keys (above) |
| Hugo `{#anchor}` attributes in Kubernetes heading paths (3,945 chunks) | stripped by the parser; re-embedded once |
| Console output rows taken as commands | column-aligned rows skipped in prompt-less console blocks |
| PostgreSQL 19 moved its function reference to `doc/src/sgml/func/`, so the recipe missed it (e.g. `pg_cancel_backend`) | recipe fixed, 33 pages added |

## 5. Remaining misses (hybrid, top 10)

| Question | What happened |
|---|---|
| "forward a local port to a database behind a bastion host" | Returns `kubectl port-forward` rather than `ssh -L`. Without the word "ssh", Kubernetes port-forwarding is the closest match. |
| "find long running queries and cancel them" | `pg_stat_activity` and `pg_cancel_backend` sit in large reference tables, and the question shares few words with them |
| "preview infrastructure changes before applying them" | Ranks generic pages above `tofu plan`. The query doesn't mention OpenTofu/Terraform, and the plan page uses different wording. |

All three are vocabulary-gap cases. Candidate remedies for later phases, to be measured first:

- query expansion with a small LLM (costly on CPU);
- synonym hints such as bastion → ssh ProxyJump;
- contextual chunk headers generated at pack-build time.

## 6. Decisions recorded

- [ADR-005](docs/adr/ADR-005-hybrid-retrieval.md) amendments:
  - fusion weights;
  - cross-encoder off by default;
  - latency well inside budget.
- [ADR-003](docs/adr/ADR-003-embedding-model.md) Phase 2 results:
  - gate 3 (reranker latency) **failed**;
  - gate 4 (granite vs bge) **not run**, because a fair comparison needs a second full embedding pass (~2 h CPU). granite stays the default.

## 7. Next: Phase 3 (local LLM answers)

1. An `LLMProvider` with llama.cpp and Ollama dialects ([ADR-004](docs/adr/ADR-004-llm-runtime.md)), behind contract tests.
2. Class-specific prompts and JSON-schema answers.
3. Answer checks:
   - citation validation;
   - command grounding against the retrieved chunks;
   - a deterministic risk classifier (tree-sitter-bash plus a rule pack);
   - confidence scores and abstaining when evidence is weak.
4. Write the DevOpsBench answer split, and benchmark ≥ 3 models per hardware profile.

Phase 3 needs a model runtime. Neither Ollama nor llama.cpp is installed on this machine, so the user should decide which one to install, or which existing endpoint to use.
