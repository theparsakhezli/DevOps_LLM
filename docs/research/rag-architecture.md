# Research: RAG architecture for a local, CPU-only DevOps documentation assistant

Status: Phase 0 research. Retrieved and checked 2026-11-30.
Companion docs: `embeddings.md` (models and runtimes) and `vector-databases.md` (storage and indexes).
Constraints: CPU-only, offline, 2 CPU / 4 GB floor shared with a 1–3B quantized LLM, retrieval under 500 ms, app under ~1 GB. The corpus is heavy in code blocks, CLI flags, config files and man pages.

Labels: **[V]** verified this session · **[S]** secondary source · **[U]** unverified / from memory · **[E]** estimate to benchmark.

---

## 1. Reference pipeline (recommended)

```
INGEST (offline, batch; may run on a bigger machine and ship as a prebuilt index)
 fetch → normalise (MD/RST/HTML/man→AST) → structure-aware chunk (code blocks atomic)
 → deterministic context header (product · version · doc title · heading path)
 → dedup (sha256 exact + SimHash/MinHash near-dup) → embed (ONNX) → SQLite + FTS5 + vectors

QUERY (online, CPU)
 normalise query → light rule-based classify/route (product, version, "command"/"concept"/"error")
 → parallel: BM25 top-50 (FTS5)  ‖  dense top-50 (exact cosine, filtered)
 → RRF fuse (k=60) → cross-encoder rerank top-20..50 (deadline-capped)
 → small-to-big expand (child → parent section, keep code block whole) → pack context with chunk IDs
 → LLM answer with inline [chunk-id] citations → post-hoc citation check → confidence / abstain
```

Budget on 2 CPU [E]: query embed 5–30 ms, BM25 5–30 ms, dense 5–30 ms, fusion under 1 ms, rerank of 20–30 pairs with MiniLM-L6 150–400 ms. **Total ≈ 200–500 ms.** LLM generation is separate and dominates (seconds).

---

## 2. Chunking for technical docs

| Technique | Recommendation | Why |
|---|---|---|
| **Parse to a structure tree first** (Markdown via `markdown-it-py`/`mistune`; RST via `docutils`; man pages via `mandoc -T markdown` or groff→HTML; HTML via `selectolax`/`lxml`) [U: tool choice] | **Do it** | Splitting on characters breaks code fences, tables and option lists. |
| **Never split a code block** | **Hard rule**: a fenced/literal block is atomic. If it exceeds max size, split only at blank lines or top-level YAML/HCL/JSON keys, and repeat the block's caption plus the language tag in each piece. | Half a `docker-compose.yml` is wrong *and* misleading. |
| **Section-aware boundaries** | Split at headings and keep the lead paragraph that introduces a code block in the same chunk. Man pages split by section (NAME, SYNOPSIS, DESCRIPTION, OPTIONS…), with **one chunk per option entry or option group** under OPTIONS. | Users ask about individual flags. |
| **Target size** | ~200–400 tokens per child chunk (hard max ~512, matching the embedder window), with **no overlap** when boundaries are structural. Overlap only applies to prose fallback splitting (~10–15%). | Small chunks match precisely. The parent supplies context. |
| **Heading-path breadcrumbs** | Store `heading_path = "nginx > Module ngx_http_proxy_module > proxy_pass"` and **prepend** it (plus product/version) to the text that gets embedded and BM25-indexed. | Cheap, deterministic, and gives much of the benefit of "contextual retrieval" (below). |
| **Parent–child / small-to-big** | Index children. At answer time, expand to the parent section (capped at ~1–1.5k tokens) or to neighbouring siblings. Store `parent_id` and `ord`. | Precision at retrieval, sufficient context at generation. |
| **Chunk kinds** | Tag `kind ∈ {prose, code, table, synopsis, option, example}` and `lang` (bash, yaml, hcl, sql, nginx, promql). | Enables routing and boosting (for example, "how do I" boosts `example`/`code`). |
| **Tables** | Keep each row group with its header row and render as Markdown. | Option tables (for example, the Docker CLI reference) are common. |

**Semantic chunking** (splitting by embedding-similarity drift) is unnecessary here. The documents are already well structured, and running an embedder at chunk time doubles ingest cost on CPU.

---

## 3. Contextual chunk headers ("contextual retrieval")

- **Anthropic's results:** prepending an LLM-written 50–100-token context to each chunk before embedding and BM25 cut the top-20 retrieval failure rate by **35%** (5.7%→3.7%) with contextual embeddings alone. Adding contextual BM25 brought it to **49%** (→2.9%), and adding reranking brought it to **67%** (→1.9%) [V].
- **Cost on our hardware:** generating a context for 100k chunks with a 1–3B model on 2 CPU, at roughly 1–5 s per chunk, takes **~1–6 days** [E]. That is not viable at user install time.
- **Recommendation:**
  1. **Default: deterministic headers.** `"{product} {version} — {doc title} — {heading path}"`, plus the man-page NAME line or the first sentence of the section. It costs nothing and is reproducible.
  2. **Optional: LLM-generated contexts produced at *index build time*** on a bigger machine or in CI, shipped inside the prebuilt index. Prompt caching does not exist locally, so batch per document and reuse the KV cache of the document prefix in llama.cpp if possible [U].
  3. Measure the delta on our eval set before paying for (2).

---

## 4. Hybrid retrieval

- **Run both legs every time.** BM25 catches exact flags and config keys (`--network host`, `max_connections`, `CrashLoopBackOff`). Dense retrieval catches paraphrases ("container keeps restarting").
- **Query-side tokenization for BM25:** keep `_ - . /` inside tokens and also emit split variants. Quote exact flags or identifiers detected in the query as FTS5 phrase terms, and OR them with the free-text terms.

## 5. Fusion: RRF vs weighted

| Method | Formula | Pros | Cons | Use |
|---|---|---|---|---|
| **RRF** (Cormack, Clarke & Büttcher, SIGIR 2009) | `score(d)=Σ 1/(k + rank_i(d))`, k≈60 | Needs no score calibration, robust, one parameter; default in LanceDB hybrid [V] and many engines [U] | Ignores score magnitude (a BM25 exact-flag hit at rank 1 counts the same as a weak rank 1) | **Default** |
| **Weighted / convex combination** | `α·norm(dense)+(1−α)·norm(bm25)` (min-max or z-score) | Can beat RRF when tuned on in-domain data [U] | Needs normalisation and a tuned α; brittle across query types | Tune later per query class |
| **Distribution-based (DBSF)** | Normalise by μ±3σ per query, then sum | Middle ground [U] | Still heuristic | Optional |

**Recommendation:** RRF with k=60 fused over **top-50 from each leg**, then the cross-encoder reranks. Because the reranker decides the final order, the choice of fusion method matters mostly for *recall@50*. Add per-class leg weights in RRF (`w_i/(k+rank)`), for example BM25 weight ↑ when the query contains a flag or identifier.

---

## 6. Query understanding (cheap first)

| Technique | CPU cost | Recommendation |
|---|---|---|
| **Rule-based classification/routing** (regex/keyword: product names, `kubectl`/`docker`/`psql` tokens, version strings like `1.29`, error patterns, `--flag` detection) | ~0 ms | **Default.** Sets metadata filters (product, version) and leg weights. |
| **Tiny classifier** (logistic regression over static model2vec embeddings, or the embedder vector) | <5 ms | Phase 2 if rules plateau. |
| **LLM-based routing / rewriting** | 1–5 s on 2 CPU [E] | Avoid in the hot path. Only for agentic or "deep" mode. |
| **Multi-query** (LLM generates 3–5 paraphrases) | 3–10 s generation + N× retrieval [E] | Optional "deep" mode only. |
| **HyDE** (LLM writes a hypothetical answer, embed that) | 2–10 s on 2 CPU [E]; hallucinated flags can *mislead* BM25/dense for exact-match docs [U] | **Not default.** |
| **Synonym / acronym expansion** (static dictionary: k8s→kubernetes, pg→postgresql, tf→opentofu/terraform, svc→service) | ~0 ms | **Default.** High value for DevOps jargon. |
| **Conversational condensation** (rewrite follow-up questions into standalone queries) | 1 LLM call | Needed for chat mode. Reuse the answering LLM with a short prompt, or use heuristics (append previous query's entities). |

---

## 7. Reranking, filtering, dedup

- **Reranking:** use a cross-encoder over fused top-20–50, deadline-capped. If it times out, fall back to RRF order. Model choices per hardware are in `embeddings.md` §5.
- **Metadata/version filtering:** store `product`, `version` (normalised semver-ish plus a `latest` flag), `doc_type`, `source_url` and `license` per chunk. Apply as a *pre-filter* on both legs (FTS5 `WHERE` join; boolean mask on dense). If a filtered search returns too few results, retry unfiltered and flag "version mismatch" in the answer.
- **Dedup:**
  - Exact: `sha256(normalised text)` per chunk and per document, which is very common across versioned docs.
  - Near-duplicate: **SimHash (64-bit) over token shingles** (cheap, Hamming ≤3) or **MinHash + LSH** (`datasketch`, Jaccard ≥0.85–0.9) [U: thresholds to tune].
  - Across versions, keep one canonical chunk and record a `versions` list instead of storing N copies. This shrinks the index and stops top-k being flooded with identical chunks.
  - At query time, apply **MMR or a same-parent cap** (≤2 chunks per parent section) for diversity.

---

## 8. Late interaction (ColBERT) — optional

- **answerai-colbert-small-v1** (33M) reports **53.79 BEIR avg**, ahead of bge-base-en (109M, 53.25) [V]. It is usable through RAGatouille, Stanford ColBERT, PyLate and fastembed (late-interaction) [U for fastembed/PyLate].
- **Storage cost:** one vector per token. At 100k chunks × ~300 tokens × 96 dims, that is ≈ **2.9 B floats ≈ 11.5 GB fp32**, and still several GB with compression [E]. That is too much as a first-stage index on 4 GB.
- **Viable use:** as a **reranker**, encoding only the top-50 candidates on the fly (≈ cost of a 33M cross-encoder) [E], or with precomputed, quantized token vectors on 16 GB boxes. Treat it as a Phase 3 experiment, not the default.

## 9. GraphRAG — not for v1

- GraphRAG (Microsoft, 2024) builds an entity/relationship graph and community summaries using **many LLM calls per chunk at ingest**. It targets global "sensemaking" questions over narrative corpora [U].
- **Why it's overkill here:** (a) ingest cost with a 1–3B CPU model would be days to weeks [E], and small models extract graphs poorly [U]. (b) DevOps questions are mostly local and factual ("which flag…", "how to configure…"), and are well served by hybrid search plus rerank. (c) Graph maintenance across doc versions adds ops complexity.
- **Cheaper alternative:** a lightweight *link graph* from existing structure (doc hyperlinks, "SEE ALSO" sections of man pages, heading hierarchy) used for neighbour expansion. No LLM needed.

## 10. Agentic RAG

- Iterative retrieve → reflect → re-query loops (Self-RAG, CRAG, ReAct-style tool use) improve multi-hop questions. But each step is an LLM call, so they **multiply latency by 3–10×** on CPU [E], and 1–3B models are unreliable at tool-calling and planning [U].
- **Recommendation:** single-shot pipeline by default. Offer an opt-in "deep" mode with **at most 2 rounds**. The model may emit `NEED_MORE: <query>` once, and a deterministic controller runs the second retrieval. No free-form agent framework.

## 11. Grounding, citations, confidence, abstention

| Technique | How | Cost | Recommendation |
|---|---|---|---|
| **Chunk IDs in the prompt** | Each context block is `[c:1234] (nginx 1.27 › proxy_pass)\n…text…`; the prompt instructs "cite as [c:ID] after each claim; use only the context". | Free | **Default** |
| **Quote-then-answer** | The model first extracts verbatim quotes (with IDs), then answers from the quotes. | ~1.3–2× output tokens [E] | Optional "strict" mode. Works better with ≥3B models [U]. |
| **Post-hoc citation verification** | For each cited sentence, check that (a) the cited ID exists in context, (b) code, flags and identifiers in the answer appear verbatim in the cited chunk, and (c) lexical/embedding overlap between sentence and chunk is above a threshold. Optionally run an NLI/cross-encoder entailment check with the reranker model [U]. | ms–100s of ms | **Default (a)+(b)+(c).** Strip or mark unsupported claims. |
| **Flag/command hallucination guard** | Extract every `--flag`, `kubectl …` subcommand and config key from the answer. Any that is absent from retrieved context is marked "unverified". | ~0 | **Default.** High value for DevOps. |
| **Retrieval-score confidence** | Features: top reranker score, margin top1−top2, BM25 and dense agreement (overlap of the two top-10s), number of chunks over threshold, filter fallback used. Map them to {high, medium, low} with thresholds calibrated on the eval set. | ~0 | **Default** |
| **Abstention** | If confidence is low (for example, top reranker logit < τ and no lexical hit for detected entities), answer "Not found in the indexed docs", show the closest sources, and suggest the product/version filter. Never let a 1–3B LLM answer from parametric memory silently. | ~0 | **Default** |

Raw reranker scores are not probabilities. LanceDB's docs make the same warning [V]. Calibrate thresholds per reranker model on the gold set.

---

## 12. Evaluation

**Build our own gold set first.** Target ~200–500 DevOps questions with gold chunk IDs and reference answers. Split into categories (flag lookup, config snippet, concept, troubleshooting, version-specific). Metrics: recall@k / nDCG@10 / MRR for retrieval (deterministic, no LLM needed), plus citation precision and abstention accuracy for answers. This runs in CI in seconds.

| Framework | What it measures | Local-model usability | Weight / notes |
|---|---|---|---|
| **RAGAS** (0.4.x) | Faithfulness, answer relevancy, context precision/recall (LLM-judged) | Works via `llm_factory` against an OpenAI-compatible local endpoint (Ollama/llama-server). **Local judges often emit invalid JSON** [S]. Version-pinning pain reported (langchain-community pins) [S] | Pulls langchain-* dependencies [S]; dev-only extra |
| **DeepEval** | Pytest-style LLM-judged metrics (G-Eval, faithfulness, hallucination) | Supports custom/local models (Ollama integration) [U] | Heavier, telemetry opt-out needed [U]; dev-only |
| **TruLens** | Feedback functions ("RAG triad"), tracing dashboard | Local providers via LiteLLM [U] | Brings dashboard deps (Streamlit) [U]; dev-only |
| **ARES** (Stanford) | Trains lightweight judges plus prediction-powered inference for confidence intervals | Requires fine-tuning classifier judges and synthetic data; GPU-oriented [U] | Research tool; skip for v1 |
| **Own harness** | Retrieval metrics + regex/flag-grounding checks + optional LLM-judge on a 7–8B local model when available | Fully offline | **Default** |

**Recommendation:** use the own harness as the gate. Use RAGAS or DeepEval as an **optional `[eval]` extra**, run occasionally with a stronger local judge (≥7B) than the answering model. A 1–3B judge is too noisy to trust [U].

---

## 13. Framework or no framework?

| Library | Fit | Dependency weight | Churn / risk | Verdict |
|---|---|---|---|---|
| **LangChain (1.0, Oct 2025)** | Agent-centric; RAG via retrievers + LCEL/LangGraph | `langchain-core` moderate; integrations are separate packages [U] | 1.0 promises no breaking changes until 2.0, LTS; 0.3 maintenance until Dec 2026 [V]. History of heavy churn before 1.0 | Not needed. Too much abstraction for a fixed pipeline. |
| **LlamaIndex** | Strongest RAG-specific toolkit (node parsers, hierarchical node parser, auto-merging retriever, fusion retriever) | `llama-index-core` moderate, many sub-packages [U] | Frequent minor releases and API moves [U] | Good **reference for ideas** (parent-child, fusion). Don't depend on it. |
| **Haystack 2.x** | Clean component/pipeline model, typed I/O, good evaluation components | Moderate [U] | Stable since 2.0 [U] | Best of the frameworks if one were required. Still unnecessary. |
| **txtai** | All-in-one embeddings DB (SQLite + Faiss/HNSW + BM25 hybrid) + pipelines | Pulls torch/transformers by default [U] | Single maintainer, steady [U] | Philosophically close to our stack, but torch-heavy. Borrow ideas. |
| **RAGatouille** | ColBERT training/indexing wrapper | torch + colbert-ai, heavy | Less active since PyLate emerged [U] | Only for a ColBERT experiment. |
| **DSPy** | Programmatic prompt/pipeline optimisation | Moderate (litellm etc.) [U] | Fast-moving [U] | Possibly useful offline to tune prompts against the eval set. Not a runtime dependency. |
| **No framework** | ~1.5–3k LOC: parsers, chunker, SQLite/FTS5 store, ONNX embedder/reranker, RRF, prompt builder, citation checker | numpy, onnxruntime, tokenizers, a Markdown/RST parser, an HTTP framework (FastAPI/Starlette), and an LLM client (llama-cpp-python or an OpenAI-compatible HTTP client) | We own it | **Recommended** |

**Decision: no framework at runtime.** The pipeline is a fixed, short chain. Every stage needs domain-specific control: code-aware chunking, flag tokenization, version filters, citation checks. Frameworks add hundreds of MB of transitive dependencies (often torch, pyarrow, langchain-* sprawl), and their churn has historically broken users [V for LangChain's own LTS reset]. Frameworks also hide the prompt and retrieval details we need to debug on small LLMs. Define narrow internal protocols (`Chunker`, `Embedder`, `Reranker`, `LexicalIndex`, `VectorIndex`, `Generator`). An optional thin adapter can later expose our retriever as a LlamaIndex/LangChain retriever for users who want that.

---

## 14. Decisions summary

| Area | Decision | Memory (100k chunks) [E] |
|---|---|---|
| Chunking | Structure-aware, atomic code blocks, 200–400-token children + parent expansion, deterministic heading-path headers | — |
| Lexical | SQLite FTS5 BM25 with code-friendly tokenchars | page cache 32–128 MB |
| Dense | Exact cosine on in-RAM int8/fp32 matrix; usearch HNSW at ≥0.5–1M | 38–154 MB |
| Fusion | Weighted RRF, k=60, top-50 per leg | ~0 |
| Rerank | Cross-encoder over top-20–50, deadline-capped | 25–300 MB |
| Query | Rules + synonym dictionary; no HyDE/multi-query in hot path | ~0 |
| Grounding | Chunk-ID citations + flag/identifier verification + calibrated abstention | ~0 |
| Eval | Own gold-set harness in CI; RAGAS/DeepEval as optional extras | dev-only |
| Framework | None at runtime | saves ~100 MB–2 GB deps |

---

## Sources (all retrieved 2026-11-30)
- Anthropic, "Introducing Contextual Retrieval": https://www.anthropic.com/engineering/contextual-retrieval (alt: https://anthropic.com/news/contextual-retrieval) ; cookbook: https://platform.claude.com/cookbook/capabilities-contextual-embeddings-guide
- Cormack, Clarke, Büttcher, "Reciprocal Rank Fusion outperforms Condorcet and individual rank learning methods", SIGIR 2009: https://plg.uwaterloo.ca/~gvcormac/cormacksigir09-rrf.pdf (not re-fetched)
- LanceDB reranking/hybrid (RRF default; score caveats): https://docs.lancedb.com/reranking ; https://docs.lancedb.com/search/index.md
- answerai-colbert-small-v1: https://huggingface.co/answerdotai/answerai-colbert-small-v1 ; https://www.answer.ai/posts/2024-08-13-small-but-mighty-colbert.html
- LangChain/LangGraph 1.0 & release policy: https://blog.langchain.com/langchain-langgraph-1dot0 ; https://docs.langchain.com/oss/python/release-policy.md ; https://docs.langchain.com/oss/python/migrate/langgraph-v1.md
- RAGAS with local LLMs (invalid-JSON issues, version pin): https://oneuptime.com/blog/post/2026-08-31-ragas-local-llm-invalid-json/view ; Haystack + Ragas llm_factory: https://docs.haystack.deepset.ai/docs/model-based-evaluation
- Microsoft GraphRAG: https://github.com/microsoft/graphrag (not re-fetched) ; HyDE: Gao et al. 2022, https://arxiv.org/abs/2212.10496 (not re-fetched)
- ARES: https://github.com/stanford-futuredata/ARES ; TruLens: https://github.com/truera/trulens ; DeepEval: https://github.com/confident-ai/deepeval ; DSPy: https://github.com/stanfordnlp/dspy ; txtai: https://github.com/neuml/txtai ; RAGatouille: https://github.com/AnswerDotAI/RAGatouille ; Haystack: https://github.com/deepset-ai/haystack ; LlamaIndex: https://github.com/run-llama/llama_index (repos not re-fetched this session; claims about them marked [U])
- datasketch (MinHash LSH): https://github.com/ekzhu/datasketch (not re-fetched)
