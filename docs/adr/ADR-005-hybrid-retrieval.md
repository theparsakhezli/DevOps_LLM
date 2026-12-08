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
