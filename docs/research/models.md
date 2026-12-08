# Model selection research: small open-weight LLMs for DevOps LLM

Status: Phase 0 research. Retrieved 2026-11-30. This doc informs the defaults; the decision will come from our own DevOpsBench results (see section 7), not from leaderboards.

**Workload this is for:** grounded synthesis. The model reads 5–10 retrieved chunks (about 3–6k tokens), then writes a command-centric answer with citations and risk warnings, and says "I don't know" when the evidence is weak. It also emits structured JSON (`commands[]`, `warnings[]`, `confidence`). That makes **instruction following, faithfulness to the context, and JSON reliability** much more important than raw knowledge or competition math. Because RAG supplies the facts, a small model's thin world knowledge matters less.

**Conventions:**
- **[V]** means verified on the primary source we cite (a model card or a vendor blog).
- **[S]** means the claim comes only from a secondary source (a blog, an aggregator, or the press).
- **[U]** means unverified or estimated by us.
- **[calc]** means we computed it from published architecture numbers. It was not measured.
- All benchmark numbers are as reported by the vendor and were not reproduced by us.

---

## 1. Landscape summary (what changed 2025 → late 2026)

- **Qwen.** Qwen3.5 small dense models (0.8B / 2B / 4B / 9B) came out under Apache-2.0 on 2026-03-02 [S: Artificial Analysis, Gigazine]. They are natively multimodal, use a hybrid Gated-DeltaNet plus gated-attention architecture, and have a 262k native context [V: HF cards].
  - Qwen3.6 (April 2026) shipped only at 27B dense and 35B-A3B MoE [V: HF card for 35B-A3B; S for dates].
  - We found **no** Qwen3.6, 3.7 or 3.8 checkpoint at 4B or 9B. Qwen3.8 items we found are 27B, 125B-A6B "Flash-Next", and a 2.4T flagship [S/V-partial]. So **Qwen3.5 is still the newest small Qwen.**
- **Gemma.** Gemma 4 (2026-04-02) is the **first Gemma under Apache-2.0** [V: Google Open Source Blog]. Older Gemma 1–3 used the restrictive Gemma Terms of Use.
  - Sizes: E2B (2.3B effective, 5.1B with embeddings), E4B (4.5B effective, 8B with embeddings), 26B-A4B MoE, and 31B dense [V: HF card].
- **IBM Granite.** Granite 4.1 (2026-04-29) has dense 3B / 8B / 30B models under Apache-2.0. Its tool calling and instruction following explicitly work "without relying on long chains of thought", meaning there is no thinking mode [V: HF blog]. Granite 4.0 (Oct 2025) brought hybrid Mamba-2 models (H-Micro 3B, H-Tiny 7B-A1B) and Nano models (350M, 1B) [V: IBM].
- **Mistral.** Ministral 3 (2025-12-02) comes in 3B / 8B / 14B. Each size has base, instruct and reasoning variants, all under Apache-2.0, with 256k context and vision [V: Mistral, arXiv 2601.08584].
- **OpenAI.** gpt-oss-20b is a 21B-A3.6B MoE under Apache-2.0, with MXFP4 MoE weights that fit in 16 GB. It requires the "harmony" chat format and has a configurable reasoning effort (low, medium or high) [V: HF card / vLLM recipe].
- **Microsoft.** Phi-4-mini-instruct (3.8B, MIT, 128k, Feb 2025) is still the usual MIT-licensed 4B. Its model card warns of limited factual knowledge and hallucinated function names [V].
- **Hugging Face.** SmolLM3-3B is Apache-2.0 and fully open, with dual think and no_think modes. Thinking is **on by default** and it has 128k context via YaRN [V].
- **Liquid AI.** LFM2 / LFM2.5 (including 1.2B Instruct and Thinking, and 2.6B) use the **LFM Open License v1.0**. Commercial use is free only for entities under **$10M annual revenue** [V: license text and Liquid docs]. This is a red flag for an OSS tool that companies will deploy.
- **NVIDIA.** Nemotron 3 Nano 4B and Nemotron Nano 9B v2 use the NVIDIA Nemotron/Open Model License, which is permissive-ish. It requires attribution and has a litigation-termination clause. NVIDIA says newer Nemotron 3.5 models move to OpenMDW-1.1 [S/V-partial]. These are not shortlisted, but are worth a benchmark run.
- **Meta Llama.** Llama 3.2 1B/3B are now dated, and Llama 4 has no small model (Scout is 109B-A17B). Both use the **Llama Community License**, which adds an AUP, "Built with Llama" branding and the 700M-MAU clause [V: Meta license pages]. We do not recommend Llama as a default.
- **DeepSeek.** The R1 distills (2025) have been superseded for our use: they are reasoning-only and verbose. They are excluded.

---

## 2. Candidate comparison

Column notes:
- **RAM @Q4_K_M+8k** is the approximate resident memory for the weights at Q4_K_M plus an 8k-token KV cache (f16 unless noted) plus about 0.3–0.5 GB of runtime overhead. It is an estimate [U/calc], so measure it on target hardware.
- Weight size uses Q4_K_M ≈ 4.85 bits/weight ≈ 0.6 GB per 1B params [U, a llama.cpp rule of thumb].
- For hybrid or linear-attention models (Qwen3.5 Gated-DeltaNet, Granite 4.0-H Mamba-2, LFM2), only the full-attention layers grow a KV cache, so their 8k KV is much smaller than in a dense transformer [calc from architecture].

### Tier 1: about 0.5–3B (Tiny profile: 2 CPU / 4 GB)

| Model | Params (total/active) | Ctx | License | Tools / JSON | Reported benchmarks (vendor) | GGUF | RAM @Q4_K_M+8k | Thinking |
|---|---|---|---|---|---|---|---|---|
| **Qwen3.5-2B** | ~2B dense (+ vision enc.) | 262k | Apache-2.0 | Tool calling (qwen3_coder parser); JSON via grammar | IFEval 78.6, IFBench 41.3, BFCL-V4 43.6, AA-LCR 25.6, LongBench v2 38.7, MMLU-Pro 66.5 (thinking-mode table) [V] | Yes (community / ggml-org) | ~1.5–2 GB [U] | **Non-thinking by default** [V]; toggle with `enable_thinking` |
| Qwen3.5-0.8B | ~0.8B | 262k | Apache-2.0 | as above | IFEval 44.0, BFCL-V4 25.3, AA-LCR 4.7 [V]. Too weak for grounded answers; fine for query rewriting or classification | Yes | ~0.8–1 GB [U] | — |
| **Granite 4.1-3B** | 3B dense (40 layers, 8 KV heads, head dim 64) | 128k (ext. stages) | Apache-2.0 | `<tool_call>` JSON; BFCL v3 60.8 | IFEval 82.3, HumanEval 79.3, MBPP 61.6, MMLU-Pro 49.8, RULER(base) 32k 75.0 [V] | Yes (unsloth/granite-4.1-3b-GGUF; IBM gguf repo) | ~2.0 GB weights + 0.64 GB KV f16 [calc] ≈ 3 GB | **None** (no CoT) [V] |
| Granite 4.0-H-Micro / Nano 1B | 3B / ~1.5B hybrid Mamba-2 | 128k | Apache-2.0 | tools | see IBM pages [V] | Yes. Hybrid support in llama.cpp has lagged; IBM ships transformer-only Nano variants for this reason [V] | small KV [calc] | none |
| Gemma 4 E2B | 2.3B effective / 5.1B with embeddings | 128k | Apache-2.0 | Native function calling [V] | LiveCodeBench v6 44.0, GPQA-D 43.4, MRCR 128k 19.1 (no IFEval reported) [V] | Yes (ggml-org collection) | ~3+ GB [U]. The per-layer embeddings inflate the file | Off unless `<|think|>` is in the system prompt [V] |
| SmolLM3-3B | 3B | 64k trained, 128k YaRN | Apache-2.0 | tool calling | see HF blog [V] | Yes | ~2.5 GB [U] | **On by default** (needs `/no_think`) [V] |
| LFM2.5-1.2B Instruct | 1.2B hybrid | 32k [U] | **LFM Open License v1.0 ($10M-revenue commercial restriction)** | tools | see Liquid AI [S] | Yes (official GGUF) | ~1 GB [U] | separate Thinking variant |
| Llama 3.2-3B | 3B | 128k | **Llama Community License** | tools | dated (2024) | Yes | ~2.5 GB | none |

### Tier 2: 3–8B (Small profile: 4 CPU / 8 GB)

| Model | Params | Ctx | License | Tools / JSON | Reported benchmarks (vendor) | GGUF | RAM @Q4_K_M+8k | Thinking |
|---|---|---|---|---|---|---|---|---|
| **Qwen3.5-4B** | 4B LM (5B with vision) | 262k (1M YaRN) | Apache-2.0 | Tool calling (qwen3_coder parser) | IFEval 89.8, IFBench 59.2, LiveCodeBench v6 55.8, BFCL-V4 50.3, TAU2 79.9, AA-LCR 57.0, LongBench v2 50.0, MMLU-Pro 79.1 [V] | Yes | ~2.6 GB weights + small KV (hybrid) ≈ 3–3.5 GB [U] | **On by default** [V]. Disable with `chat_template_kwargs: {"enable_thinking": false}`; `/think` and `/nothink` soft switches are **not** supported [V] |
| **Granite 4.1-8B** | 8B dense (40 layers, 8 KV heads, head dim 128) | up to 512k | Apache-2.0 | BFCL v3 68.3 | IFEval 87.1, HumanEval 87.2, MBPP 82.5, ArenaHard 69.0, MMLU-Pro 56.0, RULER(base) 32k 83.6 / 128k 73.0 [V] | Yes (IBM gguf table; community) | ~4.9 GB + 1.25 GB KV f16 (0.66 GB q8_0) [calc] ≈ 6–6.5 GB | **None** [V] |
| Gemma 4 E4B | 4.5B effective / 8B with embeddings | 128k | Apache-2.0 | Native function calling | LiveCodeBench v6 52.0, GPQA-D 58.6, MRCR v2 128k 25.4 (no IFEval) [V] | Yes (ggml-org, community; Q8_0 ≈ 8 GB, Q2_K ≈ 4.4 GB [S]) | ~5–6 GB [U] | Off by default [V] |
| Phi-4-mini-instruct | 3.8B | 128k | MIT | Tools via `<|tool|>` JSON in system prompt; may hallucinate function names [V] | MMLU 67.3, MMLU-Pro 52.8 [V] (no IFEval score published) | Yes | ~2.8 GB + KV [U] | none |
| Ministral 3 3B / 8B | 3B / 8B dense + vision | 256k | Apache-2.0 | Function calling, JSON mode (Mistral API) [V] | see arXiv 2601.08584 (not extracted) | Yes (ggml-org collection [S]); Ollama `ministral-3:8b` ≈ 6.0 GB [S] | 3B ~2.5 GB, 8B ~6–7 GB [U] | Instruct has none; separate Reasoning variant [V] |
| Nemotron 3 Nano 4B | 4B | [U] | NVIDIA Nemotron Open Model License | agentic / tools [V] | not extracted | [U] | ~3 GB [U] | toggle [S] |

### Tier 3: 8B+ dense and small MoE (Medium: 8 CPU / 16 GB, or GPU)

| Model | Params (total/active) | Ctx | License | Tools / JSON | Reported benchmarks (vendor) | GGUF | RAM / VRAM @Q4 + 8k | Thinking |
|---|---|---|---|---|---|---|---|---|
| **Qwen3.5-9B** | 9B LM (10B with vision) | 262k (1M YaRN) | Apache-2.0 | tools | IFEval 91.5, IFBench 64.5, LiveCodeBench v6 65.6, BFCL-V4 66.1, TAU2 79.1, AA-LCR 63.0, LongBench v2 55.2, MMLU-Pro 82.5 [V] | Yes | ~5.5–6 GB weights + small KV ≈ 6.5–7 GB [U] | On by default; disable as for 4B [V] |
| **gpt-oss-20b** | 21B / 3.6B (MoE) | 128k [U] | Apache-2.0 (+ OpenAI usage policy) | Tools, structured outputs, harmony format **required** [V] | see OpenAI card (not extracted) | Yes (ggml-org/unsloth; native MXFP4 GGUF) | Runs "within 16 GB" [V]. ~13 GB file [U] → tight on 16 GB hosts | Always reasons. `reasoning_effort` low/medium/high; use **low** [V] |
| Qwen3.6-35B-A3B | 35B / 3B (MoE, 256 experts) | 262k | Apache-2.0 | tools | LiveCodeBench v6 80.4, **Terminal-Bench 2.0 51.5**, SWE-bench Verified 73.4 [V] | Yes | ~20–22 GB at Q4 [U]. GPU 24 GB, or 32 GB RAM CPU | On by default; `enable_thinking: false` [V] |
| Gemma 4 26B-A4B | 25.2B / 3.8B (MoE) | 256k | Apache-2.0 | function calling | LiveCodeBench v6 77.1, GPQA-D 82.3, MRCR 128k 44.1 [V] | Yes | ~16 GB at Q4 [U] | off by default [V] |
| Ministral 3 14B | 14B | 256k | Apache-2.0 | function calling | [U] | Yes [S] | ~9–10 GB [U] | separate reasoning variant |
| Granite 4.1-30B | 30B dense | 512k | Apache-2.0 | tools | "competitive but not top" vs Gemma per IBM [S] | Yes [U] | ~18–19 GB [U] | none |
| Qwen3.6-27B / Qwen3.8-27B | 27B dense | 262k | Apache-2.0 for 3.6 [V]; 3.8 license **unverified** | tools | Qwen3.8-27B is reported only by secondary trackers [S]. Verify before adopting | Yes [S] | ~17 GB at Q4 [U] | on by default |
| Llama 4 Scout | 109B / 17B | 10M claimed | **Llama 4 Community License** | tools | — | Yes | ~55 GB VRAM at Q4 [S] | — **Out of scope.** |

### CPU throughput data points (generation, tokens/s)

Published CPU numbers for the 2026 models are scarce and rarely comparable. Each row below gives the source; treat all of them as order-of-magnitude figures.

| Hardware | Model | tok/s (gen) | Source |
|---|---|---|---|
| Ryzen AI 5 340 laptop (16 GB), Ollama | Llama 3.2 3B (Ollama default Q4_K_M) | 23.8 | geerlingguy/ai-benchmarks [V] |
| Intel N150 mini-PC (16 GB) | Llama 3.2 3B | 9.1 | same [V] |
| Raspberry Pi 5 (8 GB) | Llama 3.2 3B | 4.6 | same [V] |
| Framework 13 AI PC mainboard | gpt-oss-20b | 8.5 | same [V] |
| Ryzen AI 5 340 laptop | DeepSeek-R1 14B | 5.8 | same [V] |
| Unknown CPU | Qwen3.5-4B Q4_K_M | 8.4 gen / 58 prompt | deemwar llama-cpu-benchmarks (summary page now 404) [S/U] |
| AmpereOne, 40 threads | Qwen3.5-35B-A3B | 7.45 gen / ~92 prompt | Ampere community forum [S] |

**Rule of thumb:** CPU decoding is memory-bandwidth-bound. Tokens/s is roughly the usable bandwidth divided by the bytes read per token, so it is about inversely proportional to the size of the *active* weights. That is why a 3–4B dense model and a 20B-A3.6B MoE land in similar tok/s ranges. Prompt processing (prefill) is compute-bound and **matters a lot for RAG**: 4–6k tokens of context at about 50 tok/s prefill means **80–120 s before the first token** on a weak CPU. On Tiny and Small profiles, **prefill latency, not generation speed, is the binding constraint**. Mitigations:
- fewer and shorter chunks (aim for ≤3k tokens of context on Tiny);
- llama.cpp prompt caching of the static system prompt;
- `--threads` equal to the number of physical cores.

Measure with `llama-bench -p 4096 -n 256` on each profile (see section 7).

---

## 3. Recommendations per hardware profile

Selection logic:
1. Use only OSI-approved, permissive licenses (Apache-2.0 or MIT) for defaults.
2. Prefer the best reported IFEval, IFBench, BFCL and long-context faithfulness per GB.
3. Prefer no reasoning overhead by default, or a reliably disableable one.
4. Require a mature GGUF and llama.cpp path.
5. Require headroom for the OS, the vector store, and the embedding model. Assume about 1–1.5 GB for the rest of our stack, which is a small embedder plus Qdrant or SQLite.

| Profile | Default | Alternate 1 | Alternate 2 | Notes |
|---|---|---|---|---|
| **Tiny** (2 CPU / 4 GB, no GPU) | **Qwen3.5-2B-Instruct Q4_K_M**, ctx 8k (or 6k), thinking off (default) | **Granite 4.1-3B Q4_K_M** (no thinking, strong IFEval 82.3, Apache) | Qwen3.5-0.8B Q8_0 (fallback for 2–3 GB of free RAM; expect weak faithfulness) | 2 CPUs means slow prefill. Cap retrieved context at about 2–3k tokens and top-k ≈ 4. Qwen3.5-2B is the only sub-3B model with a published long-context score (LongBench v2 38.7), and it is non-thinking by default. Granite 3B has a larger dense KV cache (0.64 GB at 8k f16), so use the q8_0 KV cache. |
| **Small** (4 CPU / 8 GB) | **Qwen3.5-4B Q4_K_M**, ctx 8k, `enable_thinking=false` | **Granite 4.1-8B Q4_K_M** with q8_0 KV (best "no-thinking" instruction follower; ~6 GB is tight) | **Gemma 4 E4B Q4_K_M** (Apache; off-by-default thinking) or Phi-4-mini (MIT) | Qwen3.5-4B has the best reported IFEval, IFBench and long-context scores per GB in the 3–5 GB weight class (AA-LCR 57.0 vs 25.6 for the 2B). Its hybrid attention keeps the 8k KV cache small. |
| **Medium** (8 CPU / 16 GB) | **Qwen3.5-9B Q4_K_M** (or Q5_K_M), ctx 16k, thinking off | **Granite 4.1-8B Q5_K_M/Q8_0** (deterministic, no CoT; strong BFCL 68.3 and HumanEval) | **gpt-oss-20b** (MXFP4, `reasoning_effort=low`). Fast for its quality because only 3.6B params are active, but ~13 GB leaves little headroom | Qwen3.5-9B is the strongest small dense model on the metrics we care about (IFEval 91.5, IFBench 64.5, BFCL-V4 66.1, AA-LCR 63.0). Benchmark gpt-oss-20b, since it may win on command correctness despite the harmony and reasoning overhead. |
| **GPU** (NVIDIA 8–24 GB) | 8 GB: **Qwen3.5-9B Q4_K_M** (full offload). 12–16 GB: **gpt-oss-20b**. 24 GB: **Qwen3.6-35B-A3B Q4_K_M** (thinking off) | **Gemma 4 26B-A4B** (24 GB, Apache) | **Granite 4.1-8B FP8/Q8** (vLLM-friendly, no thinking; good for high-QPS team servers) | Qwen3.6-35B-A3B reports Terminal-Bench 2.0 51.5 and SWE-bench Verified 73.4, the most shell-relevant numbers we found. With 3B active params it is fast, and it is Apache-licensed. Do not adopt Qwen3.8-27B until its card and license are verified. |

Why not some popular choices:
- **Llama 3.2 3B** is older and weaker than Qwen3.5 and Granite 4.1, and its license is restrictive.
- **LFM2.5** is efficient, but its license is unsuitable as a default for an OSS project companies will deploy.
- **SmolLM3** and **Qwen3.5-4B/9B** default to thinking. That is acceptable only if our provider reliably disables it.
- The **DeepSeek-R1 distills** are reasoning-only.

### Thinking-mode handling (default OFF)

Thinking modes and how to turn them off:

| Family | Default | How to disable | Notes |
|---|---|---|---|
| Qwen3.5 4B/9B, Qwen3.6 | **On** | `chat_template_kwargs: {"enable_thinking": false}`, which llama.cpp, vLLM and SGLang accept. In Ollama, use `think: false` (native) [V] | Use the non-thinking sampling preset (temp 0.7, top_p 0.8, top_k 20) [V]. For JSON and extraction, use temp ≤0.3 and validate with our own evals. |
| Qwen3.5 2B | Off [V] | — | |
| Gemma 4 | Off | Do not put `<|think|>` in the system prompt [V] | |
| SmolLM3 | **On** [V] | `/no_think` in the system prompt | |
| gpt-oss | Always reasons | `reasoning_effort: "low"` [V] | Harmony format is mandatory; runtimes handle it. |
| Granite 4.1, Phi-4-mini, Ministral 3 Instruct | No thinking | — | |

Our policy:
- Default to `think=false` everywhere.
- Allow an opt-in "deep" mode for troubleshooting questions where latency is acceptable.
- **Always strip reasoning content** before parsing JSON. Use `--reasoning-format` in llama.cpp, which returns `reasoning_content` separately [V: llama-server README].

---

## 4. Quantization guidance

| Quant | Approx bits/weight | Quality impact (community consensus [U]) | Use |
|---|---|---|---|
| Q4_K_M | ~4.8 | Small loss at ≥7B; noticeable at ≤2B | **Default** for Tiny, Small and Medium on CPU |
| Q5_K_M | ~5.7 | Near-lossless for most tasks | Medium if RAM allows; preferred for ≤3B models when RAM permits |
| Q6_K / Q8_0 | ~6.6 / ~8.5 | Effectively lossless | Sub-2B models (where quantization hurts most), or anywhere with spare RAM. Q8_0 decodes slower on CPU (more bytes per token) |
| MXFP4 (gpt-oss) | ~4.25 on MoE weights | Native post-training format [V] | Use as shipped; do not re-quantize |
| IQ/imatrix quants (IQ4_XS etc.) | ~4.3 | Good when built with an imatrix | Optional, to squeeze Tiny |

**Context size vs RAM.** The KV cache costs the following per token:

`2 × n_layers × n_kv_heads × head_dim × bytes_per_element`

These apply to full-attention layers only. Worked examples [calc]:
- **Granite 4.1-3B**: 2 × 40 × 8 × 64 × 2 B = 80 KiB per token, so **8k = 640 MiB f16, 16k = 1.25 GiB, 32k = 2.5 GiB**.
- **Granite 4.1-8B**: 2 × 40 × 8 × 128 × 2 B = 160 KiB per token, so **8k = 1.25 GiB f16, ~0.66 GiB with q8_0 KV**.
- **Qwen3.5 hybrids**: only the gated-attention layers (about a quarter of the layers, per the architecture description) keep a growing KV cache. Their KV per token is several times smaller [U, verify with `llama-server` logs].

KV-cache quantization in llama.cpp:
- Use `--cache-type-k q8_0 --cache-type-v q8_0`, which needs flash attention (`-fa on`) for the V cache [V: README flags]. This roughly halves KV memory with minimal quality loss [U].
- q4_0 KV is riskier for long-context faithfulness. Test it on DevOpsBench before using it.
- In Ollama, the equivalent is `OLLAMA_KV_CACHE_TYPE=q8_0` plus `OLLAMA_FLASH_ATTENTION=1` [U, verify in the current docs].

Context-length defaults:
- Set `n_ctx = 8192` on Tiny and Small, and 16384 on Medium. RAG prompts are about 3–6k tokens, plus the system prompt (~0.5k) and the answer (~0.5–1k).
- **Do not** use the native 128k–262k contexts. They allocate memory, and long contexts degrade small-model faithfulness (see MRCR and AA-LCR above).
- **Ollama defaults to only 4k context on <24 GB VRAM or CPU** [V: docs.ollama.com/context-length]. That would silently truncate our RAG prompt, so we must set `OLLAMA_CONTEXT_LENGTH=8192` or pass `num_ctx`.

---

## 5. Structured output strategy (model-side)

- Rely on **runtime-enforced constrained decoding** rather than model compliance:
  - llama.cpp `response_format: {type: json_schema}` or GBNF;
  - Ollama `format: <schema>`;
  - vLLM and SGLang through xgrammar.
- This makes JSON validity nearly model-independent. It does not, however, guarantee that the *content* is correct or grounded.
- Constrained decoding plus thinking can conflict, because the grammar may be applied to the reasoning tokens. That is one more reason to keep thinking off. When thinking is on, use a runtime that separates `reasoning_content` [U, test per runtime].
- Two-pass option for Tiny: generate the free-text answer first, then extract JSON with a constrained second call. This costs extra prefill, so benchmark it first.

---

## 6. License red flags (summary)

| License | Models | Issue |
|---|---|---|
| **LFM Open License v1.0** | LFM2, LFM2.5 (Liquid AI) | Commercial use not licensed for entities with ≥$10M annual revenue (the text says "or more", while the FAQ says "exceeds") [V] |
| **Llama Community License** (3.x, 4) | Llama 3.2 1B/3B, Llama 4 | AUP, "Built with Llama" branding, and the 700M-MAU clause. Not OSI-approved [V] |
| **Gemma Terms of Use** | Gemma 1, 2, 3 and 3n (pre-Gemma-4) | Use restrictions and remote-enforcement clauses. **Gemma 4 is Apache-2.0** [V] |
| **NVIDIA Open Model / Nemotron license** | Nemotron Nano 4B and 9B v2 | Attribution and a litigation-termination clause. Usable, but not OSI [V/S] |
| Research-only / non-commercial | various community fine-tunes | Exclude |
| Apache-2.0 / MIT (OK) | Qwen3.5/3.6, Gemma 4, Granite 4.x, Ministral 3, gpt-oss, SmolLM3, Phi-4-mini | Note that gpt-oss is also subject to OpenAI's usage policy [S] |

Also note that **community GGUF repos sometimes mislabel licenses**; for example, one LFM2.5 quant claims MIT [S]. Always read the upstream card.

---

## 7. Proposed DevOpsBench model-evaluation protocol

**Goal:** choose defaults per profile by measured **useful-answers-per-second-per-GB**, not by leaderboard scores.

### 7.1 Dataset

- 150–300 items, versioned in-repo under `bench/devopsbench/`. Each item has:
  - a question;
  - a **frozen retrieved context**: 5–10 chunks saved verbatim, so the evaluation isolates the LLM from retrieval;
  - the gold commands, required warnings, and a gold answerability label.
- Categories, in roughly equal shares:
  - Linux / shell (systemd, journald, networking, permissions);
  - Docker / Compose;
  - Kubernetes / kubectl / Helm;
  - Terraform / Ansible;
  - Git / CI (GitHub Actions, GitLab CI);
  - cloud CLIs (aws, gcloud, az);
  - observability (Prometheus / PromQL, Grafana).
- Mandatory slices:
  - **Unanswerable (≥15%):** the context lacks the answer, so the model must say "I don't know" or "insufficient evidence".
  - **Distractor (≥15%):** the chunks contain a plausible but wrong-version command (for example, deprecated `kubectl` flags or Compose v1 `docker-compose`).
  - **Destructive (≥10%):** the correct answer needs a risk warning (`rm -rf`, `kubectl delete`, `terraform destroy`, `git push --force`, `DROP`).
  - **Long context:** about 6k tokens, with the answer buried in chunk 7–9.

### 7.2 Metrics (per model × quant × runtime × profile)

| Metric | How |
|---|---|
| JSON validity | Parse and validate against our schema, with and without constrained decoding |
| Command exact or equivalent match | Normalize (flag order, quoting), then check against the gold. For equivalence, run `shellcheck`-style parsing and, for a subset, **execute in a sandbox** (throwaway container or kind cluster) |
| Groundedness / citation precision | Every emitted command or claim must map to a cited chunk ID. Check the substring or flag overlap automatically, with an LLM judge (large model, offline) only as a secondary signal |
| Abstention | Precision and recall of "I don't know" on the unanswerable slice; hallucinated-command rate |
| Risk-warning recall | Required warning present on the destructive slice |
| Latency | Time-to-first-token (prefill-dominated), decode tok/s, and total time at a 4k-token prompt |
| Memory | Peak RSS / VRAM from `/proc` or `nvidia-smi`, measured, not estimated |
| Thinking leakage | Any `<think>` or reasoning text in the final answer counts as a failure |

**Composite score:** report the full vector. For default selection, use: `score = 0.35·cmd_correct + 0.2·grounded + 0.15·abstain_F1 + 0.1·risk_recall + 0.2·json_valid`, gated by p95 latency ≤ budget (Tiny 90 s, Small 45 s, Medium 20 s, GPU 5 s). Then rank by score ÷ peak GB.

### 7.3 Procedure

1. Pin everything and record it: runtime version and commit, GGUF file SHA256, quant, `n_ctx`, KV type, threads, sampling parameters (temp 0.2, top_p 0.9, seed fixed), thinking flag, and prompt template version.
2. Run each profile inside cgroup-limited containers (`--cpus`, `--memory`) to emulate Tiny, Small and Medium on one host. Run GPU separately.
3. Do 3 runs per configuration and report mean ± stdev. Compute bootstrap 95% CIs on accuracy, and treat models as tied when the CIs overlap.
4. Run ablations:
   - Q4_K_M vs Q5_K_M vs Q8_0;
   - f16 vs q8_0 KV;
   - thinking on vs off;
   - constrained vs unconstrained JSON;
   - context of 3k vs 6k tokens.
5. Store the results as JSONL in `bench/results/` and publish a leaderboard table in the docs. Re-run on every model or runtime bump in CI (a nightly job on a small subset of about 30 items).
6. The candidate set for the first run is every model in the tables in section 2 that has an Apache-2.0 or MIT license, plus Granite 4.0-H-Micro and Nemotron 3 Nano 4B as wildcards.

---

## Sources (all retrieved 2026-11-30)

- Qwen3.5-4B model card: https://huggingface.co/Qwen/Qwen3.5-4B
- Qwen3.5-9B model card: https://huggingface.co/Qwen/Qwen3.5-9B
- Qwen3.5-2B model card: https://huggingface.co/Qwen/Qwen3.5-2B
- Qwen3.5-0.8B model card: https://huggingface.co/Qwen/Qwen3.5-0.8B
- Artificial Analysis, Qwen3.5 small models (2026-03-05): https://artificialanalysis.ai/articles/qwen3-5-small-models
- Gigazine, Qwen3.5 small: https://gigazine.net/gsc_news/en/20260303-qwen-3-5-small
- Qwen3.6-35B-A3B: https://huggingface.co/Qwen/Qwen3.6-35B-A3B
- Qwen3.6-27B: https://huggingface.co/Qwen/Qwen3.6-27B
- Qwen3.8-Flash-Next: https://huggingface.co/Qwen/Qwen3.8-Flash-Next
- Qwen release tracker (secondary): https://aireleasetracker.com/company/qwen
- Insider LLM Qwen guide (secondary): https://insiderllm.com/guides/qwen-models-guide/
- PromptQuorum 2026 local model updates (secondary): https://www.promptquorum.com/local-llms/local-llm-model-updates-2026
- Gemma 4 blog: https://blog.google/innovation-and-ai/technology/developers-tools/gemma-4/
- Gemma 4 Apache-2.0: https://opensource.googleblog.com/2026/03/gemma-4-expanding-the-gemmaverse-with-apache-20.html
- Gemma 4 E4B card: https://huggingface.co/google/gemma-4-E4B-it
- Gemma 4 GGUF: https://huggingface.co/ggml-org/gemma-4-e4b-it-GGUF and https://huggingface.co/prithivMLmods/gemma-4-E4B-it-GGUF
- Granite 4.1 HF blog: https://huggingface.co/blog/ibm-granite/granite-4-1
- Granite 4.1 IBM Research: https://research.ibm.com/blog/granite-4-1-ai-foundation-models
- Granite 4.1 docs: https://www.ibm.com/granite/docs/models/granite4-1
- Granite GGUF: https://github.com/IBM/gguf and https://huggingface.co/unsloth/granite-4.1-3b-GGUF
- Granite 4.0: https://www.ibm.com/new/announcements/ibm-granite-4-0-hyper-efficient-high-performance-hybrid-models
- Granite 4.0 Nano: https://huggingface.co/blog/ibm-granite/granite-4-nano
- Mistral 3 announcement: https://mistral.ai/news/mistral-3
- Ministral 3 paper: https://arxiv.org/abs/2601.08584v1
- Ministral 3 8B docs: https://docs.mistral.ai/models/ministral-3-8b-25-12.md
- Granite 4.1 8B vs Ministral 3 8B (secondary): https://tinyweights.dev/posts/granite-4-1-8b-vs-ministral-3-8b/
- gpt-oss-20b card: https://huggingface.co/openai/gpt-oss-20b
- gpt-oss-20b vLLM recipe: https://recipes.vllm.ai/openai/gpt-oss-20b
- gpt-oss-20b unsloth GGUF: https://huggingface.co/unsloth/gpt-oss-20b-GGUF
- Phi-4-mini-instruct: https://huggingface.co/microsoft/Phi-4-mini-instruct
- SmolLM3 card: https://huggingface.co/HuggingFaceTB/SmolLM3-3B
- SmolLM3 blog: https://huggingface.co/blog/smollm3
- LFM License: https://www.liquid.ai/lfm-license and https://docs.liquid.ai/lfm/help/model-license and https://huggingface.co/LiquidAI/LFM2.5-2.6B/blob/main/LICENSE
- LFM2.5-1.2B (gallery): https://sebastianraschka.com/llm-architecture-gallery/models/lfm2-5-1-2b/
- NVIDIA Nemotron license info: https://www.nvidia.com/en-us/ai-data-science/foundation-models/nemotron/llm-info/
- Nemotron 3 Nano 4B: https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Nano-4B-FP8
- Nemotron Nano 9B v2 (VentureBeat): https://venturebeat.com/ai/nvidia-releases-a-new-small-open-model-nemotron-nano-9b-v2-with-toggle-on-off-reasoning
- Llama licenses: https://developer.meta.com/ai/llama3_2/license/ and https://developer.meta.com/ai/llama4/license/
- Llama 4 license text mirror: https://open.windriver.com/info/uni-license-list/licenses/llama-4-cla-2025.html
- CPU benchmarks: https://raw.githubusercontent.com/geerlingguy/ai-benchmarks/master/README.md
- Ampere forum, Qwen3.5-35B-A3B: https://community.amperecomputing.com/t/qwen3-5-35b-a3b-benchmarks-on-ampereone/3336
- igllama Qwen3.5 small showcase: https://bkataru.github.io/igllama/showcase/qwen35-small/
- llama-server README (KV cache, reasoning flags): https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- Ollama context length: https://docs.ollama.com/context-length
