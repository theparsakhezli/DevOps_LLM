# ADR-004: LLM runtime and provider abstraction

- Status: Accepted for runtime/abstraction. **Default model choices are Proposed** until Phase 3 DevOpsBench runs.
- Date: 2026-11-30
- Research: [../research/models.md](../research/models.md), [../research/inference-runtimes.md](../research/inference-runtimes.md)

## Context

Every serious local runtime (llama.cpp `llama-server`, Ollama, vLLM, SGLang, LocalAI, llamafile) exposes an OpenAI-compatible `/v1/chat/completions`. They differ in the details we depend on: turning "thinking" off, JSON-schema constrained output, context size (Ollama silently defaults to a small context unless told otherwise, which would truncate our RAG prompt), and where reasoning text is returned.

## Decision

### Abstraction

```text
LLMProvider (protocol): chat(messages, schema?, max_tokens, stream) -> stream/obj; health(); model_info()
 └─ OpenAICompatibleProvider(base_url, api_key?, dialect)
      dialects:
        llamacpp  – chat_template_kwargs{enable_thinking:false}, response_format json_schema, n_ctx from server
        vllm      – chat_template_kwargs, guided/structured outputs
        ollama    – uses native /api/chat for num_ctx + think:false + format=<schema>
        generic   – strict OpenAI fields; strip <think>…</think> post hoc; JSON validated + 1 repair retry
ModelManager (optional): ollama pull/list/show; HF GGUF download with pinned sha256 (for llama.cpp)
```

Each dialect has a contract test suite (structured output, thinking off, context ≥ 8k honoured, streaming) that runs in CI against a tiny model.

### Runtimes

| Install path | Default runtime | Why |
|---|---|---|
| Docker Compose | **llama.cpp `llama-server`** (CPU image; CUDA image in the `gpu` profile) | MIT, no telemetry, best CPU performance, smallest footprint, JSON-schema/grammar enforcement, API key support, `/metrics` |
| `pip install` | **Auto-detect Ollama** at `localhost:11434`, otherwise a configured `llama-server` URL, otherwise any OpenAI-compatible URL | Ollama is what most users already have |
| Multi-user GPU | vLLM (optional profile) | Throughput. TGI is in maintenance mode, so we don't use it. |

### Default models (Proposed, to be confirmed by benchmark; thinking off)

| Profile | Default | Alternates |
|---|---|---|
| Tiny (2 CPU / 4 GB) | Qwen3.5-2B Q4_K_M, 8k ctx | Granite 4.1-3B; Qwen3.5-0.8B Q8_0 |
| Small (4 CPU / 8 GB) | Qwen3.5-4B Q4_K_M, 8k ctx | Granite 4.1-8B Q4 (tight); Gemma 4 E4B |
| Medium (8 CPU / 16 GB) | Qwen3.5-9B Q4_K_M/Q5_K_M, 16k ctx | Granite 4.1-8B Q5/Q8; gpt-oss-20b (low reasoning) |
| GPU 8 / 16 / 24 GB | Qwen3.5-9B / gpt-oss-20b / Qwen3.6-35B-A3B | Gemma 4 26B-A4B |

Licence policy for **defaults**: Apache-2.0 / MIT only. Llama Community License, LFM (revenue-capped) and Nemotron-licensed models may be user-selected but are never defaults. GGUF files are pinned by repo, revision and SHA-256. Licence labels on community GGUF uploads are not trusted; we check the upstream model card.

## Consequences

- The core never imports a runtime SDK, only `httpx`. Switching runtimes is a config change.
- We maintain small dialect shims and their tests.
- The model table is expected to churn. It lives in `models/catalog.toml`, not in code.

## Phase 3 decisions (2026-12-08)

The project owner asked for a model that runs on an ordinary laptop, and for **no data leaks**. That changed three things:

1. **Runtime: llama.cpp `llama-server` everywhere,** not just in Docker Compose. It is MIT-licensed, has no telemetry, is started with `--host 127.0.0.1 --no-webui`, and is pinned to build b13056 with the release SHA-256 verified. Ollama becomes an optional user-supplied endpoint (`--endpoint`), not the pip default.
2. **Models come only from official publishers** (the vendor, or ggml-org), pinned by revision and SHA-256. Qwen3.5-2B has no official GGUF, so the Phase 0 Tiny default was replaced:

   | id | file | answers-v0 correct | unsafe | grounded | role |
   |---|---|---|---|---|---|
   | **granite-4.1-3b** (IBM, Q4_K_M, 2.1 GB) | official | **85%** | 0% | 87% | **default** |
   | qwen3.5-0.8b (ggml-org, Q8_0, 0.8 GB) | official | 75% | 0% | 54% | ultra-light; its "insufficient evidence" signal is unreliable |

3. **Privacy is enforced, not configured.** A process-wide network guard refuses non-loopback connections and DNS during `ask`/`eval-answers`. The LLM client refuses non-local endpoints unless `DEVOPSLLM_ALLOW_REMOTE_LLM=1` is set, and answers carry `data_left_machine`. See [../privacy.md](../privacy.md).

Context runs at 4,096 tokens (prompts measured at ~1.6k tokens). That did *not* measurably reduce llama-server memory (3.4–4.1 GB RSS, dominated by the model file), but it is sufficient. Output size is bounded by `maxLength` constraints in the JSON schema, which llama.cpp enforces during generation.

Implementation notes that supersede the Consequences section above:
- The client uses the standard library (`urllib`), so there is no `httpx` dependency.
- The model table lives in `src/devopsllm/llm/catalog.py`, not in a TOML file.
- Only the llama.cpp and generic dialects exist so far. The vLLM and Ollama-native dialects (native `num_ctx`) are not implemented.
