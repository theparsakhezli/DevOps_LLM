# Research: Embedding models, rerankers, and inference runtimes

Status: Phase 0 research. Retrieved and checked 2026-11-30.
Scope: the models DevOps LLM could use to embed and rerank about 100k+ chunks of technical documentation (Docker, Kubernetes, man pages, nginx, PostgreSQL, Git, Ansible, OpenTofu, Prometheus). The text is full of code, CLI flags and config files. Everything must run on CPU, offline, on hardware from **2 CPU / 4 GB** (shared with a 1–3B quantized LLM) up to **8 CPU / 16 GB**. The app's own memory budget is about 1 GB, and the retrieval latency target is under 500 ms.

Labels used in this document:
- **[V]**: verified this session against a cited primary source (model card, paper, vendor docs).
- **[S]**: secondary source such as a mirror or aggregator.
- **[U]**: unverified. Recalled from memory or estimated. Re-check before relying on it.
- **[E]**: engineering estimate, derived arithmetically or by rule of thumb. Must be benchmarked in Phase 1.

---

## 1. Key takeaways

1. **Benchmark numbers from different suites cannot be compared.** MTEB v1 English "Retrieval (15)" (also called BEIR-15), MTEB English v2 "Retrieval (10)", CoIR, and "MTEB Code v1" are different suites. A model's score on one says nothing about its score on another. The tables below name the suite for every number.
2. **The corpus is code-heavy, so CoIR / MTEB-Code matters more than general BEIR.** On the same table, IBM's numbers put `granite-embedding-small-english-r2` (47M) at **53.4 CoIR** against **45.8** for `bge-small-en-v1.5` and **47.1** for `e5-small-v2` [V]. Its general retrieval is identical to bge-small (53.9 on MTEB-v2 Retrieval) [V]. It also handles 8192 tokens, where bge-small handles 512 [V].
3. **Licenses rule out several strong models.** jina-embeddings v3 and v5 are **CC BY-NC 4.0** [V]. EmbeddingGemma is under the **Gemma Terms of Use**, which is not an OSI license and carries use-policy restrictions [V]. None of these should be the default for an Apache/MIT-style open-source project.
4. **Small 384-dimension encoders are the right size for 2 CPU / 4 GB.** At 22–47M parameters they need about 30–200 MB of RAM in ONNX. A 0.3–0.6B model (EmbeddingGemma, Qwen3-0.6B, bge-m3) improves quality, but it makes ingesting 100k+ chunks on 2 cores take hours, and it competes with the LLM for memory [E].
5. **Avoid PyTorch at runtime.** An ONNX Runtime stack (fastembed, or `onnxruntime` + `tokenizers` directly) needs tens of MB of wheels. A torch-based stack needs hundreds of MB for CPU-only torch, or more than 2 GB if pip resolves the default CUDA wheels on Linux [U: sizes vary by platform and version].
6. **Reranking is the most expensive part of the CPU budget.** Running a cross-encoder over 30–50 candidates costs roughly linear in parameters × tokens. On 2 cores, only MiniLM- or TinyBERT-class cross-encoders (4–33M) plausibly fit inside 500 ms. A 0.3–0.6B reranker takes seconds [E].

---

## 2. Embedding models

### 2.1 Comparison table

| Model | Params | Dims (MRL?) | Max tokens | License | General retrieval score (suite) | Code retrieval | CPU / ONNX / quant | Approx. RAM (weights, fp32 → int8) |
|---|---|---|---|---|---|---|---|---|
| **sentence-transformers/all-MiniLM-L6-v2** | 22M | 384 (no) | 256 (trained at 128) [U] | Apache-2.0 | ~41.9 MTEB v1 Retrieval-15 [U] | weak [U] | Very fast; ONNX in fastembed [U] | ~90 MB → ~25 MB [E] |
| **mixedbread mxbai-embed-xsmall-v1** | 22.7M [V] | 384 [V] | 4096 [V] | Apache-2.0 [V] | not checked | not checked | Based on all-MiniLM-L6-v2 [V]; ONNX on HF [U] | ~90 MB → ~25 MB [E] |
| **BAAI bge-small-en-v1.5** | 33M | 384 (no) | 512 | MIT | 51.68 MTEB v1 Retrieval-15 [U]; **53.9** MTEB-v2 Retrieval-10 [V, IBM table] | **45.8 CoIR** [V, IBM table] | fastembed's **default** model [V]; quantized ONNX available | ~130 MB → ~35 MB [S/E] |
| **intfloat e5-small-v2** | 33M | 384 | 512 | MIT | **48.5** MTEB-v2 Retrieval-10 [V, IBM table] | **47.1 CoIR** [V] | ONNX exports exist [U]; needs `query:`/`passage:` prefixes | ~130 MB → ~35 MB [E] |
| **IBM granite-embedding-small-english-r2** | 47M [V] | 384 [V] | **8192** [V] | Apache-2.0 [V] | 50.9 BEIR-15; **53.9** MTEB-v2 Retrieval-10 [V] | **53.4–53.8 CoIR** (zero-shot, no CoIR training data) [V] | ModernBERT architecture; ONNX availability/fastembed support **[U]**, needs a Phase 1 spike | ~190 MB → ~50 MB [E] |
| **Snowflake arctic-embed-s (v1)** / xs | 33M / 22M | 384 | 512 | Apache-2.0 | ~51.98 / ~50.15 MTEB v1 Retrieval [U] | not checked | ONNX on HF [U] | ~130 MB [E] |
| **BAAI bge-base-en-v1.5** | 109M | 768 | 512 | MIT | 53.25 MTEB v1 Retrieval-15 [U] | not checked | fastembed-supported [V] | ~440 MB → ~110 MB [E] |
| **nomic-embed-text-v1.5** | 137M | 768 (MRL to 64) | 8192 | Apache-2.0 | ~53 MTEB v1 Retrieval [U] | not checked | fastembed / Ollama supported [U]; `search_query:` prefixes | ~550 MB → ~140 MB [E] |
| **nomic-embed-text-v2-moe** | 475M total / ~305M active [V] | 768 (MRL to 256) [V] | 512 [U] | Apache-2.0 [V] | 52.86 BEIR [V] | not checked | Multilingual MoE; MoE inference on CPU is awkward | ~1.9 GB fp32 [E] |
| **IBM granite-embedding-english-r2** | 149M [V] | 768 [V] | 8192 [V] | Apache-2.0 [V] | 53.1 BEIR-15; 56.4 MTEB-v2 Retrieval-10 [V] | **54.8–55.3 CoIR** [V] | ModernBERT; ONNX [U] | ~600 MB → ~150 MB [E] |
| **Alibaba gte-modernbert-base** | 149M [V] | 768 [V] | 8192 [V] | Apache-2.0 [V] | 55.33 BEIR; 64.38 MTEB-en avg [V] | **79.31 CoIR** as self-reported on the model card [V]; *not comparable to IBM's CoIR-10 numbers (likely a different task subset or version) [U]* | ModernBERT; ONNX [U] | ~600 MB → ~150 MB [E] |
| **Snowflake arctic-embed-m-v2.0** | ~305M [U] | 768 (MRL→256) [V] | 8192 [U] | Apache-2.0 [V] | **55.4** MTEB-R nDCG@10 (54.9 at 256d) [V, paper] | not checked | Multilingual | ~1.2 GB fp32 [E] |
| **mixedbread mxbai-embed-large-v1** | 335M [S] | 1024 (MRL, binary-friendly) | 512 | Apache-2.0 [S] | 54.39 MTEB v1 Retrieval-15 [S] | not checked | Heavy for 2 CPU | ~1.3 GB fp32 [E] |
| **BAAI bge-m3** | 568M [V] | 1024 dense + sparse + ColBERT [V] | 8192 [V] | MIT [V] | 54.60 MMTEB Retrieval [V, Qwen table] | not checked | Multilingual; strong but heavy | ~2.2 GB fp32 / ~0.6 GB int8 [E] |
| **Google EmbeddingGemma-300m** | 300M [V] | 768 (MRL 512/256/128) [V] | 2048 [V] | **Gemma Terms of Use** (not OSI) [V] | 69.67 MTEB English v2 *mean-task* (not the retrieval subset) [V] | **68.76 MTEB Code v1** [V] | Official QAT Q8_0/Q4_0 checkpoints lose under 0.5 pt [V]; GGUF/Ollama/ONNX available [U] | ~1.2 GB fp32; ~200–300 MB Q4/Q8 [E] |
| **Qwen3-Embedding-0.6B** | 0.6B, 28 layers [V] | 1024 (MRL) [V] | 32k [V] | Apache-2.0 [V] | **61.83** MTEB English v2 Retrieval; 70.70 mean [V] | MTEB-Code reported in paper, not on card [U] | GGUF via llama.cpp/Ollama; instruction-prompted queries | ~2.4 GB fp32; ~0.6 GB Q8 [E] |
| **jina-embeddings-v3** | 570M [U] | 1024 (MRL) | 8192 | **CC BY-NC 4.0** [V] | not checked | not checked | **License excludes it** | n/a |
| **jina-embeddings-v5-text-small / -nano** (Feb 2026) | 677M / 239M [V] | MRL [U] | not checked | **CC BY-NC 4.0** [V] | 71.7 MTEB English v2 avg (small) [V] | not checked | llama.cpp / MLX builds [V]; **license excludes it** | n/a |
| **multilingual-e5-small / -large-instruct** | 118M / 560M | 384 / 1024 | 512 | MIT | 53.47 MTEB-en v2 Retrieval (large-instruct) [V] | n/a | Only needed if the corpus becomes multilingual | — |
| **model2vec potion-base-8M** (static) | 8M (vocabulary table) [V] | 256 [U] | unbounded (no attention) | MIT [U] | ~31 MTEB Retrieval [S, conflicting sources] | weak [U] | numpy only, roughly 100–1000× faster than transformers [V, Qdrant] | ~30 MB [S] |

Notes:
- "IBM table" means the comparison table on the granite-embedding-small-english-r2 model card, which evaluated e5-small-v2, bge-small and granite on the same harness. It is the most like-for-like code-retrieval comparison found for the small models.
- The MTEB v1 Retrieval-15 numbers marked [U] come from model cards/leaderboard snapshots recalled from memory and were not re-fetched.
- Most models need query/document **prompt prefixes**: bge uses `Represent this sentence for searching relevant passages:` on queries; e5 uses `query:`/`passage:`; nomic uses `search_query:`/`search_document:`; EmbeddingGemma uses `task: search result | query:` and `title: … | text:` [V]. Qwen3 queries take an instruction. Getting the prefixes wrong costs several points of nDCG. Each model needs its prefix config in a registry.

### 2.2 Static embeddings (model2vec / potion)
- **What they are:** a token→vector lookup table distilled from a sentence transformer (potion-base-8M is distilled from bge-base-en-v1.5) [V]. There are no attention layers, so word order and context are lost.
- **Speed:** Qdrant embedded 32.9M passages on a laptop CPU in 35 minutes, against an estimated ~53 days for a transformer [V].
- **Quality:** retrieval is about 31 on MTEB [S], well below bge-small's ~52. That is too weak to be the primary retriever for DevOps Q&A, where phrasing matters.
- **Possible uses:** (a) cheap near-duplicate detection or clustering at ingest; (b) an "ultra-low" fallback profile when no transformer fits; (c) a fast first-stage alongside BM25. **Not the default.**

### 2.3 Memory math for vectors (independent of model)

| Corpus | float32 | float16 | int8 | binary (1 bit/dim) |
|---|---|---|---|---|
| 100k × 384 | **153.6 MB** | 76.8 MB | 38.4 MB | 4.8 MB |
| 100k × 768 | **307.2 MB** | 153.6 MB | 76.8 MB | 9.6 MB |
| 100k × 1024 | 409.6 MB | 204.8 MB | 102.4 MB | 12.8 MB |
| 500k × 384 | 768 MB | 384 MB | 192 MB | 24 MB |

These figures are exact arithmetic. Matryoshka truncation (for example 768 → 256) reduces memory proportionally, at a cost of 0.5–1 nDCG points per halving at moderate sizes. For Arctic-m-v2 at 256d the cost was 0.5 pt [V]. For EmbeddingGemma, 768→256 costs 1.3 pt mean on MTEB-en v2 [V].

### 2.4 Ingest-time cost on CPU [E]
- A small 33M encoder on 2 cores with ONNX at ~256–400 tokens per chunk handles on the order of **50–200 chunks/s**, so 100k chunks take **~10–35 min**. A 149M model is about 4–5× slower (**~1–2.5 h**). A 0.6B model is roughly 15–20× slower (**many hours**). All of these numbers need benchmarking.
- The query side is a single short text, so ~5–30 ms for small models and ~50–200 ms for 0.3–0.6B on 2 cores [E]. Query-time embedding is never the bottleneck. Ingest time and the reranker are.
- **Implication:** model choice should be fixed per index (store `model_id`, `dims` and `prefix_config` in index metadata). Switching models forces a full re-embed, so offer prebuilt index downloads for the default model.

---

## 3. Rerankers (cross-encoders)

The workload is reranking **30–50 candidates** of ~200–400 tokens (query + chunk) per question. Cost scales with roughly *params × candidates × seq_len*. ONNX int8 helps where the CPU has VNNI/dot-product instructions, and can be *slower* on some CPUs [V, arXiv 2609.16085, measured on a vision model].

| Reranker | Params | Max tokens | License | Quality evidence | Est. CPU latency, 40 cand × ~320 tok, 2 cores [E] | Notes |
|---|---|---|---|---|---|---|
| **FlashRank: ms-marco-TinyBERT-L-2-v2** | ~4M (~4 MB) [V] | 512 | Apache-2.0 [U] | weakest, "competitive precision" [V] | **~20–60 ms** | No torch/transformers [V]; good for the 2 CPU floor |
| **cross-encoder/ms-marco-MiniLM-L-6-v2** | 22M | 512 | Apache-2.0 | MS MARCO-trained classic; weaker on out-of-domain/code [U] | **~150–400 ms** | ONNX in fastembed `TextCrossEncoder` [U] |
| **ms-marco-MiniLM-L-12-v2** (FlashRank ~34 MB) | 33M [V] | 512 | Apache-2.0 | FlashRank calls it "best performance for cross-encoders" in its set [V] | ~300–800 ms | |
| **mxbai-rerank-xsmall-v1** | 70.8M [V] | 512 | Apache-2.0 [V] | 43.9 nDCG@10 on an 11-dataset BEIR subset [V] | ~0.5–1.5 s | DeBERTa-v3 xsmall |
| **mxbai-rerank-base-v1** | ~184M [U] | 512 | Apache-2.0 [U] | better than xsmall [U] | ~1.5–3 s | |
| **BAAI bge-reranker-base** | 278M [U] | 512 | MIT [U] | solid English/Chinese baseline [U] | ~2–4 s | ONNX exports exist [V] |
| **Alibaba gte-reranker-modernbert-base** | 149M [U] | 8192 [U] | Apache-2.0 [V] | strong per Alibaba card [U] | ~1–2.5 s | ModernBERT; good 16 GB option |
| **BAAI bge-reranker-v2-m3** | 568M [V] | 8192 | Apache-2.0 [U] | strong multilingual; community reports it beats Qwen3-Reranker-0.6B in some tests [S] | **~4–10 s** fp32; int8 export ~569 MB vs 2.27 GB fp32 [S] | No published CPU benchmark found [V]; GPU-class |
| **mxbai-rerank-base-v2** | ~0.5B (494M) [V] | long [U] | Apache-2.0 [V] | 55.57 BEIR nDCG@10 [V] | ~4–10 s | Qwen2-based; LLM-style reranker |
| **Qwen3-Reranker-0.6B** | 0.6B [V] | 32k | Apache-2.0 [V] | 61.82 MTEB-R when reranking Qwen3-0.6B top-100 [V] | ~5–12 s | GGUF/ONNX community builds [S]; LLM yes/no-logit scoring |
| **jina-reranker-v2-base-multilingual / v3** | 278M / — | — | **CC BY-NC 4.0 per Jina commercial terms [V]**; some Jina pages say legacy v1/v2 are Apache [conflicting, U] | — | — | **Exclude** until the license is clarified |

The latency figures are extrapolated from parameter counts, not measured. Phase 1 must benchmark them on a 2-vCPU VM.

**Design implications**
- On 2 CPU, rerank **top-20–30 with MiniLM-L6** (or TinyBERT-L2 if the LLM is already eating the CPU). Truncate each pair to ~256 tokens. Cap rerank time with a deadline and fall back to fused order if it is exceeded.
- On 8 CPU / 16 GB, use **gte-reranker-modernbert-base or bge-reranker-base** over top-30–50. Treat **bge-reranker-v2-m3 / Qwen3-Reranker-0.6B** as an opt-in "quality mode" with a 2–5 s budget.
- Run the reranker in the same ONNX Runtime session pool as the embedder, and set `intra_op_num_threads` explicitly so it doesn't fight llama.cpp for cores.
- **Late interaction** (answerai-colbert-small-v1, 33M, 53.79 BEIR avg, beating bge-base at 3.3× smaller [V]) can rerank the top-100 more cheaply than a cross-encoder, because document token vectors can be precomputed. The cost is storage (one vector per token). See rag-architecture.md §8.

---

## 4. Runtimes

| Runtime | What you install | Approx. install weight [U unless noted] | Model coverage | Pros | Cons |
|---|---|---|---|---|---|
| **sentence-transformers** | `torch`, `transformers`, `huggingface_hub`, `scikit-learn`, `scipy` … | CPU-only torch wheel ~200–700 MB; **default Linux pip pulls CUDA wheels → 2+ GB** unless `--index-url .../cpu` is used | Everything on HF | Reference implementation; also supports ONNX/OpenVINO backends (v3+) [U]; CrossEncoder API | Heavy; slow cold-start; hard to keep torch off Linux installs via plain `pip install` |
| **fastembed (Qdrant)** | `onnxruntime`, `tokenizers`, `huggingface_hub`, `numpy`, `pillow`? | **~50–100 MB** total [U] | Curated list: bge-small (default [V]), bge-base, nomic, e5, mxbai, gte, jina (license!), sparse (SPLADE/BM42/bm25), late-interaction (ColBERT), cross-encoders [U: check current list] | No torch; quantized ONNX; same model IDs everywhere; also a Rust crate [V] | Only curated models; custom ONNX needs a manual add (`add_custom_model` [U]) |
| **Raw onnxruntime + tokenizers** | `onnxruntime` (~15–25 MB wheel), `tokenizers` (~3–8 MB) [U] | **~30–50 MB** | Anything exportable with `optimum` (done offline at build time) | Smallest, full control, any ModernBERT model | You own pooling, normalisation, prefixes, batching (~200 LOC) |
| **llama.cpp (llama-cpp-python / llama-server `--embedding`)** | One C++ build (shared with the LLM) | Already present if the LLM runs on llama.cpp | GGUF models: nomic, bge, EmbeddingGemma, Qwen3-Embedding, Qwen3-Reranker (`--reranking`) [U] | Single runtime for LLM + embeddings + rerank; Q8/Q4 | Batching/throughput for bulk ingest is weaker than ORT [U]; competes with the LLM in the same process |
| **Ollama `/api/embed`** | Separate server | Separate daemon | nomic-embed-text, mxbai-embed-large, bge-m3, EmbeddingGemma, Qwen3-Embedding [U] | Easiest for users who already run Ollama | Extra server process; no official reranker endpoint [U]; HTTP overhead per batch |
| **model2vec** | `numpy`, `tokenizers` | ~10 MB | potion-* static models | Tiny, instant | Low quality (see §2.2) |

**Recommendation:** use **onnxruntime + tokenizers behind an `Embedder` interface**, with fastembed as a convenience implementation for its curated models. Keep torch/sentence-transformers out of the runtime dependency set. Allow it only in an optional `[dev]`/`[export]` extra used to export ONNX files. Add an optional `OllamaEmbedder`/`LlamaCppEmbedder` adapter so users who already run those can reuse them. The adapter must still record which model produced the index.

---

## 5. Recommendations per hardware profile

| Profile | Embedder (default) | Reranker | Vectors in RAM (100k chunks) | Model RAM [E] | Notes |
|---|---|---|---|---|---|
| **Floor: 2 CPU / 4 GB** (LLM ~1–2.5 GB) | **granite-embedding-small-english-r2** (47M, 384d, Apache, 8k ctx, best small-model CoIR), int8 ONNX. **Fallback if the ONNX spike fails: bge-small-en-v1.5** (fastembed default, MIT) | **ms-marco-MiniLM-L-6-v2** ONNX over top-20–30 (TinyBERT-L2 if CPU-starved) | 38 MB int8 / 154 MB fp32 | ~50–200 MB embedder + ~25–90 MB reranker | Total app ≈ 300–500 MB including SQLite cache and Python |
| **Mid: 4 CPU / 8 GB** | same embedder (so prebuilt indexes stay compatible) | **bge-reranker-base** or **gte-reranker-modernbert-base** over top-30 | same | +~150–300 MB | |
| **High: 8 CPU / 16 GB** | Option: **granite-embedding-english-r2** or **gte-modernbert-base** (768d); requires a separate index | gte-reranker-modernbert-base top-50; opt-in **bge-reranker-v2-m3 / Qwen3-Reranker-0.6B** int8 "quality mode" | 77 MB int8 / 307 MB fp32 | +~0.6–1.2 GB | Qwen3-Embedding-0.6B (61.83 MTEB-en v2 Retrieval) as an opt-in "max quality" index if users accept hours-long ingest |

**Why not EmbeddingGemma as default?** Its quality per parameter is excellent, with 68.76 MTEB-Code at 300M and QAT Q4 that barely degrades [V]. But the Gemma Terms of Use add a use policy and redistribution conditions on top of any open-source licence. Shipping prebuilt indexes or bundled weights makes us a redistributor. Offer it as an opt-in adapter that the user downloads themselves.

**Why not bge-m3 by default?** Dense + sparse + ColBERT from one model is attractive, but at 568M it is too heavy for the 2 CPU floor, and FTS5 BM25 already covers lexical matching for exact flags and identifiers.

**Phase 1 validation tasks**
1. Export granite-small-r2 and bge-small to ONNX (fp32 + dynamic int8). Measure chunks/s on 2 vCPU and recall@10 / nDCG@10 on a 200-question DevOps gold set (see rag-architecture.md §12).
2. Benchmark MiniLM-L6, TinyBERT-L2, bge-reranker-base and gte-reranker-modernbert-base at 20/30/50 candidates on 2 and 8 vCPU.
3. Confirm the licenses of every shipped weight file from its own LICENSE or model card at release time.

---

## Sources (all retrieved 2026-11-30)
- IBM granite-embedding-small-english-r2 model card (comparison table incl. e5-small-v2, bge-small, CoIR): https://huggingface.co/ibm-granite/granite-embedding-small-english-r2
- Granite Embedding R2 paper: https://arxiv.org/abs/2508.21085 ; repo: https://github.com/ibm-granite/granite-embedding-models/
- Qwen3-Embedding-0.6B model card: https://huggingface.co/Qwen/Qwen3-Embedding-0.6B ; paper: https://arxiv.org/abs/2506.05176 ; blog: https://qwenlm.github.io/blog/qwen3-embedding
- Qwen3-Reranker-0.6B: https://huggingface.co/Qwen/Qwen3-Reranker-0.6B ; community note on quality vs bge-reranker-v2-m3: https://www.ollama.com/dengcao/Qwen3-Reranker-0.6B
- EmbeddingGemma model card: https://gemma.ai/models/embeddinggemma/model-card-v1/ (redirect from https://ai.google.dev/gemma/docs/embeddinggemma/model_card) ; paper arXiv 2509.20354
- Snowflake Arctic-Embed 2.0: https://arxiv.org/html/2412.04506v2 ; https://www.snowflake.com/en/engineering-blog/snowflake-arctic-embed-2-multilingual
- Nomic Embed v2 MoE: https://huggingface.co/nomic-ai/nomic-embed-text-v2-moe ; https://arxiv.org/abs/2502.07972
- gte-modernbert-base: https://huggingface.co/Alibaba-NLP/gte-modernbert-base ; gte-reranker-modernbert-base: https://huggingface.co/Alibaba-NLP/gte-reranker-modernbert-base
- bge-m3: https://huggingface.co/BAAI/bge-m3 ; https://build.nvidia.com/baai/bge-m3/modelcard
- mxbai-embed-large-v1: https://huggingface.co/mixedbread-ai/mxbai-embed-large-v1 ; mxbai-embed-xsmall-v1: https://mixedbread.com/blog/mxbai-embed-xsmall-v1
- mxbai rerankers: https://www.mixedbread.com/docs/reranking/models/mxbai-rerank-base-v2 ; https://huggingface.co/mixedbread-ai/mxbai-rerank-xsmall-v1
- Jina licensing: https://jina.ai/en-US/models/jina-embeddings-v3/ ; https://jina.ai/COMMERCIAL-LICENSE-TERMS.pdf ; jina-embeddings-v5: https://jina.ai/news/jina-embeddings-v5-text-distilling-4b-quality-into-sub-1b-multilingual-embeddings ; https://huggingface.co/jinaai/jina-embeddings-v5-text-small
- model2vec / potion: https://huggingface.co/minishlab/potion-base-8M ; Qdrant "Embedding at the speed of light": https://qdrant.tech/articles/embedding-at-the-speed-of-light/
- answerai-colbert-small-v1: https://huggingface.co/answerdotai/answerai-colbert-small-v1 ; https://www.answer.ai/posts/2024-08-13-small-but-mighty-colbert.html
- FlashRank: https://github.com/PrithivirajDamodaran/FlashRank ; https://pypi.org/project/FlashRank
- bge-reranker-v2-m3 ONNX/int8 exports: https://huggingface.co/onebrain-ai/onebrain-rerank-v1 ; https://huggingface.co/EmbeddedLLM/bge-reranker-v2-m3-onnx-o3-cpu
- INT8 portability study: https://arxiv.org/pdf/2609.16085
- fastembed: https://github.com/qdrant/fastembed ; https://qdrant.tech/documentation/embeddings/fastembed/
- MTEB leaderboard (for re-verifying [U] numbers): https://huggingface.co/spaces/mteb/leaderboard
