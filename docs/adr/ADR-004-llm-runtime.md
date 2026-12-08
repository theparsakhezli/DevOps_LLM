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
