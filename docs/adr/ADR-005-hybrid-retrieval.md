# ADR-005: Hybrid retrieval: BM25 + dense + RRF + cross-encoder rerank; no RAG framework

- Status: Accepted (Phase 0). Parameters will be tuned in Phase 2.
- Date: 2026-11-30
- Research: [../research/rag-architecture.md](../research/rag-architecture.md)

## Context

DevOps queries mix exact identifiers (`proxy_pass`, `CrashLoopBackOff`, `-lntp`, error strings) with paraphrased intent ("what's using my port"). Pure vector search misses exact tokens, and pure BM25 misses paraphrase. A small LLM cannot recover from bad context, so retrieval quality is the product.

## Decision

Pipeline (every stage is a small internal interface):

1. **Query analysis (rules first, cheap):** class (`command | troubleshooting | configuration | security | architecture | conceptual`), detected software and version (`nginx`, `k8s 1.35`), and quoted error strings. A rule/keyword classifier ships first. An embedding-similarity classifier against labelled exemplars is the upgrade. No LLM call on the hot path.
2. **Lexical:** FTS5 BM25, top 50, with an exact-phrase boost for quoted errors and identifiers.
3. **Dense:** exact cosine search, top 50.
4. **Metadata filters** applied to both: software, version (when given or detected), licence (for exports).
5. **Fusion:** Reciprocal Rank Fusion (k = 60), with per-class weights (e.g. command and troubleshooting tilt lexical, conceptual and architecture tilt dense).
6. **Rerank:** cross-encoder on the fused top 20–30, under a time budget. On timeout, use the fused order.
7. **Context assembly:** top 4–8 chunks, small-to-big (parent-section expansion when the budget allows), per-source diversity cap, chunk IDs as `[S1]…[Sn]`, total ~3–5k tokens depending on profile.
8. **Confidence:** computed from reranker scores, agreement and grounding (see [security-model §4](../security/security-model.md)). Abstain below the threshold.

**No runtime dependency on LangChain, LlamaIndex or Haystack.** The pipeline is short and fixed, and every stage needs corpus-specific control. Frameworks add 100 MB–2 GB of dependencies and API churn.

Deferred, to be measured before adoption: HyDE and multi-query expansion (an extra LLM call is too expensive on CPU), LLM-generated contextual chunk headers (feasible only at pack-build time on bigger hardware), ColBERT late interaction, GraphRAG (overkill for reference docs), agentic multi-hop retrieval.

## Consequences

- We own about 1–2k lines of retrieval code, but it is fully testable and debuggable (`devopsllm search --explain` shows the BM25, dense, fused and rerank ranks per hit).
- Retrieval works with no LLM at all (`devopsllm search`).

## Phase 2 measurements (2026-12-08)

Benchmark: DevOpsBench retrieval-v0 (85 questions, document-level gold;
[evaluation/dataset/retrieval-v0.jsonl](../../evaluation/dataset/retrieval-v0.jsonl)). Index: 12 sources, 33,608 vectors. Machine: 12-core workstation. Reports:
[baseline](../../evaluation/reports/retrieval-v0-baseline.md), [tuned](../../evaluation/reports/retrieval-v0-tuned.md).

| config | hit@1 | hit@5 | hit@10 | MRR@10 | p50 / p95 ms |
|---|---|---|---|---|---|
| BM25 (prose + identifiers) | 0.49 | 0.80 | 0.86 | 0.614 | 42 / 89 |
| dense (granite-small-r2) | 0.65 | 0.92 | 0.95 | 0.758 | 16 / 29 |
| **hybrid, tuned (default)** | **0.66** | **0.95** | **0.96** | **0.778** | 68 / 123 |
| hybrid, equal weights + MiniLM rerank (top 25) | 0.61 | 0.89 | 0.95 | 0.730 | 3,039 / 4,112 |

**Amendments to the decision above:**

1. **Fusion weights.** Dense 1.0, the two BM25 lists 0.5 each, RRF k = 60, software boost 0.2. Equal weights did not beat dense alone (MRR 0.754 vs 0.758); halving the lexical lists did. The weights were picked on the same 85 questions they were scored on, and one question moves a metric by ≈ 0.012, so a held-out set is needed before claiming finer gains.
2. **Cross-encoder reranking is off by default.** `cross-encoder/ms-marco-MiniLM-L6-v2` *lowered* every metric (MRR 0.754 → 0.730) and took ~2.9 s per query on 12 threads. That is 10× the 300 ms budget, and 2-vCPU hosts would be slower still. Truncating passages to ~256 tokens cut latency by only ~20% and lowered quality further. The model was trained on MS MARCO web queries, not technical documentation. Reranking stays available as `devopsllm search --rerank`. A technical-domain reranker is a future experiment, not a default.
3. Retrieval latency is well inside the < 500 ms target without the reranker.
