# ADR-003: Embedding and reranking models; ONNX Runtime, no PyTorch at runtime

- Status: Proposed. Becomes Accepted once Phase 1 confirms the ONNX export and CPU latency.
- Date: 2026-11-30
- Research: [../research/embeddings.md](../research/embeddings.md)

## Context

Embeddings and reranking must run locally on CPU (2 vCPU minimum), on technical English heavy with code and flags, under permissive licences, without pulling in a ~2 GB PyTorch install.

## Decision

| Role | Default | Fallback | Medium/GPU option |
|---|---|---|---|
| Embedder | `ibm-granite/granite-embedding-small-english-r2` (47M params, 384-d, 8k ctx, Apache-2.0; CoIR 53.4 vs 45.8 for bge-small per IBM) | `BAAI/bge-small-en-v1.5` (MIT, fastembed default, proven ONNX) | `granite-embedding-english-r2` or `gte-modernbert-base` (768-d, separate index) |
| Reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2` (ONNX) on the top 20–30, with a hard time budget | none (fused order) | `gte-reranker-modernbert-base` / `bge-reranker-base` on the top 30–50. `bge-reranker-v2-m3` / `Qwen3-Reranker-0.6B` as an opt-in "quality mode" |

- **Runtime:** ONNX Runtime + `tokenizers` (via fastembed or a thin wrapper of our own). Quantized int8 ONNX where quality holds up on DevOpsBench.
- Model files are pinned by revision and SHA-256 in `models/manifest.toml`, and downloaded once (with offline support).
- The index records `embedding_model@revision`. A mismatch refuses to query and asks for `devopsllm reindex`.

## Excluded by licence

EmbeddingGemma (Gemma terms) and jina-embeddings v3+ / jina-reranker (non-commercial) are excluded. They may be user-configured, but never shipped as defaults.

## Phase 1 gates

1. Granite R2 exports to ONNX and matches PyTorch embeddings (cosine > 0.999). Otherwise we switch to bge-small.
2. Embedding throughput on 2 vCPU is high enough to build the MVP corpus in under an hour.
3. Reranker p95 is under ~300 ms for 25 pairs on 2 vCPU. Otherwise we lower k or disable it on the Tiny profile.
4. Granite R2 beats bge-small on DevOpsBench retrieval recall@10. If not, the simpler, more proven model wins.

## Phase 1 measurements (2026-11-30)

Hardware: 12-core x86-64 Windows workstation, Python 3.14, onnxruntime 1.32. The inputs were 256 real chunks from the knowledge base (mean ~196 tokens, max ~500) rather than short test strings. Short strings overstated throughput by more than 10×.

| Gate | Result |
|---|---|
| 1 ONNX ≡ PyTorch | **Pass.** Cosine min/mean 1.0/1.0 against float32 sentence-transformers for both granite-small-r2 and bge-small. ONNX is also faster than PyTorch (granite 17 vs 8.7 chunks/s, bge 17 vs 12.9 at 12 threads). |
| 2 MVP corpus < 1 h on 2 vCPU | **Fail.** 2 threads: granite 6.2, bge 8.8 chunks/s. 4 threads: 9.6 / 12.4. 12 threads: ~15–18 for both. The models are compute-bound at real chunk lengths. Int8 ONNX gave ≤ 1.3× speed-up at cosine 0.96–0.99 vs fp32, so it is not adopted. |
| 3 Reranker latency | Phase 2 |
| 4 Recall@10 granite vs bge | Phase 2 (decides the default) |

**Memory.** ONNX Runtime's CPU arena retains peak activation memory, so batch 32 measured 2.2 GB RSS. Batch 8 with `enable_cpu_mem_arena = False` measures ~290 MB at ~15% throughput cost. That is the default now, and it keeps the app inside the < 1 GB budget.

**Real-corpus throughput is lower than the benchmark.** Building the first 7 sources (22,433 chunks, 20,015 after dedup) ran at **~4–6 chunks/s on 12 threads**. The benchmark sample used ~196 tokens per chunk, but documentation chunks run longer: header plus body, with atomic blocks up to 1,200 tokens, and granite reads up to 1,024 tokens. Scaled down, a 2-vCPU host would need an estimated **3–6 hours for 20k chunks**. Lowering the embedding window to 512 tokens is the obvious speed lever, but it is a retrieval-quality trade-off, so it will be measured in Phase 2.

**Consequences of the gate-2 failure.**

- The first full build is a one-time cost of several hours on 2–4 vCPU. Every later `update` embeds only new or changed text, because the embedding cache is keyed by `sha256(model, header + text)`. The full-scale check of that claim is in [PHASE_1_REPORT.md](../../PHASE_1_REPORT.md).
- For the Tiny profile, the recommended path becomes **prebuilt vectors for redistributable sources** (the ADR-009 knowledge packs), built once on bigger hardware. The pack format is a Phase 2+ item.
- granite-small-r2 stays the provisional default until gate 4. bge-small is ~40% faster at 2 threads, so it wins if recall is equal.

## Phase 2 results (2026-12-08)

- **Gate 3, reranker latency: fail.** MiniLM-L6 took p50 2.9 s for 25 pairs on 12 threads, and it also lowered retrieval quality. Reranking is off by default ([ADR-005](ADR-005-hybrid-retrieval.md) Phase 2 amendments).
- **Gate 4, granite vs bge recall: not run.** A fair comparison needs the whole corpus embedded twice (~2 h of CPU for bge). granite-small-r2 dense retrieval reaches hit@10 0.95 and MRR 0.758 on retrieval-v0, so it stays the default. The comparison will run when the bge index is built for the Tiny-profile speed question (it is ~40% faster at 2 threads).
