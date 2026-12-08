# Inference runtime research: DevOps LLM

Status: Phase 0 research. Retrieved 2026-11-30.

Markers used below:
- **[V]** = verified on official docs or repo.
- **[S]** = secondary source only.
- **[U]** = unverified, or our own judgment.

**What we need from a runtime:**
- It runs CPU-only on 2–8 cores and 4–16 GB of RAM.
- It works with NVIDIA GPUs as well.
- It exposes an OpenAI-compatible `/v1/chat/completions` endpoint.
- It enforces JSON-schema output.
- It lets us switch thinking off.
- It ideally serves `/v1/embeddings` too, so one process can cover the whole stack.
- It has a permissive license, no phone-home, and a small Docker image.

---

## 1. Comparison matrix

| Runtime | License | CPU perf | GPU support | OpenAI-compatible API | Structured output | Embeddings endpoint | Install ease | Footprint | Docker image |
|---|---|---|---|---|---|---|---|---|---|
| **llama.cpp `llama-server`** | MIT [V] | **Best-in-class** for GGUF on x86/ARM (AVX2/AVX-512/NEON); reference implementation | CUDA, ROCm/HIP, Vulkan, Metal, SYCL [V] | `/v1/chat/completions`, `/v1/completions`, `/v1/responses`, `/v1/embeddings`, `/v1/models`, rerank [V] | **`response_format` JSON-schema + GBNF grammars** [V]; tool calling via `--jinja` (default on) [V] | Yes (`--embeddings`, rerank) [V] | Medium: one binary or container, but you choose and download the GGUF yourself (`-hf repo` auto-download) [V] | Smallest (tens of MB binary) [U] | `ghcr.io/ggml-org/llama.cpp:server` (+ `-cuda`, `-vulkan`, … variants) [V] |
| **Ollama** | MIT (repo still MIT as of v0.32.x, Aug 2026) [S] | Good (llama.cpp-derived plus its own engine) [U] | CUDA, ROCm, Metal [U] | `/v1/chat/completions`, `/v1/completions`, `/v1/embeddings`, `/v1/models`, `/v1/responses` [V]; no `tool_choice`, logprobs or `n` [V] | Native `format: <JSON schema>`; OpenAI `response_format` "works" [V] (json_schema detail not stated on page) | Yes (`/api/embed`, `/v1/embeddings`) [V] | **Easiest**: `ollama pull`, model registry, auto-offload | Medium (~1–3 GB image with GPU libs [U]) | `ollama/ollama` [U] |
| **vLLM** | Apache-2.0 [U] | CPU backend exists [V: API docs] but is not its strength | **Best GPU throughput** (paged attention, continuous batching) | Full OpenAI server | xgrammar-based structured outputs (JSON schema, regex, choice) [V] | Yes (pooling/embedding models) [U] | Medium–hard (CUDA wheels, large) | Large (multi-GB image) | `vllm/vllm-openai` [U] |
| **SGLang** | Apache-2.0 [U] | Not a CPU target [U] | NVIDIA/AMD; very fast, RadixAttention prefix caching [U] | OpenAI-compatible [U] | xgrammar / constrained decoding [U] | Yes [U] | Medium–hard | Large | `lmsysorg/sglang` [U] |
| **LM Studio** | **Proprietary** desktop app (free for home and work since 2025-07-08) [V]; app terms limit use to "personal and/or internal business purposes" [V-cached] | Good (llama.cpp + MLX engines) | CUDA/Vulkan/Metal | Yes (local server) [U] | JSON schema [U] | Yes [U] | Easy GUI; not headless-first | Desktop app | No official server image [U]. **Not OSS, so not a default** |
| **llamafile** (Mozilla.ai) | Apache-2.0 [U] | Good; embeds llama.cpp. v0.10.0 (2026-03-20) rebuilt the core and added GPU; v0.10.5 (Aug 2026) [S] | Yes since 0.10 [S] | Via embedded llama-server [U] | Inherits llama.cpp [U] | Inherits [U] | **Single-file executable** (great for "download-and-run") | Small | Not needed |
| **MLX / mlx-lm** | MIT [U] | Apple Silicon only (unified memory) | Apple GPU | `mlx_lm.server` OpenAI-ish [U] | Limited [U] | Limited [U] | Easy on macOS (`pip install mlx-lm`) | Small | n/a (macOS) |
| **LocalAI** | MIT [V] | Wraps llama.cpp etc. | Backends per image: CPU, CUDA 12/13, ROCm, SYCL, Vulkan, Metal [V] | Broad OpenAI surface (chat, embeddings, audio, images) [V] | Grammar/JSON via llama.cpp backend [U] | Yes [V] | Medium (many moving parts; v4.8/4.9 in 2026 [S]) | Large (multi-backend) | `localai/localai` [U] |
| **KoboldCpp** | **AGPL-3.0** (own code; bundled llama.cpp MIT) [S] | Good (llama.cpp fork) | CUDA/Vulkan/ROCm fork | `/v1/chat/completions`, `/v1/completions`, `/v1/embeddings`, `/v1/responses` on :5001 [S] | Grammar [U] | Yes [S] | Easy single exe | Small | Community [U]. AGPL is awkward to bundle |
| **HF TGI** | Apache-2.0 | n/a | GPU | Messages API (OpenAI-compatible) | Grammar/JSON | No (TEI is separate) | — | Large | **Maintenance mode**: only minor fixes are accepted; HF points new deployments to vLLM / SGLang [V: README]. Archive date claims are [S]. **Do not adopt** |
| **ONNX Runtime GenAI / Foundry Local** | ORT-GenAI MIT [U]; Foundry Local SDK MIT, **CLI under Microsoft Software License Terms** [V] | Good on Windows/NPU; ONNX models only | DirectML/CUDA/NPU | Foundry Local: "fully compatible" chat completions, dynamic port [V]. GA 2026-04-09 [V] | [U] | [U] | Easy on Windows | Medium | No Linux server image focus [U] |
| **Docker Model Runner** (newer) | [U] | Uses llama.cpp (default engine) [V] | vLLM backend on Linux/NVIDIA (Desktop ≥4.54) [V] | OpenAI- and Ollama-compatible APIs [V] | Inherits engine [U] | [U] | Built into Docker Desktop/Engine; Compose `models:` support [V] | Small | Is Docker itself |
| **Lemonade** (AMD, newer) | [U] | llama.cpp + Ryzen AI NPU | ROCm/Vulkan/NPU | OpenAI API at `:13305/api/v1`, plus Ollama/Anthropic compatibility layers [V-AMD] | [U] | [U] | Easy on Windows/AMD | Small | [U] |

**Notes on recent changes and concerns (Ollama, 2025–2026):**
- **Desktop app license.** The Ollama desktop app initially shipped without a license (July 2025) [S].
- **Telemetry and privacy.** Per Ollama's privacy policy as summarized by secondary sources, local prompts and responses are not collected. Ollama does collect usage and diagnostic metadata: app version, device info, IP/location, and model-download metadata [S].
- **Cloud models.** "Ollama Cloud" models forward prompts to third-party hosts [S]. Disabling cloud features removes cloud models and web search, but is not documented as a telemetry opt-out [S].
- **Exposed instances.** Exposed, unauthenticated Ollama instances are a known attack surface. Rapid7-attributed reporting says ~79% of exposed hosts list cloud-routed models [S]. **Ollama has no built-in API key**, so never publish port 11434.
- **Small default context.** The default context is **4k tokens on <24 GiB VRAM / CPU** [V]. Set `OLLAMA_CONTEXT_LENGTH=8192`. The OpenAI-compatible API **cannot** set `num_ctx` [V], so use the native API `options.num_ctx` or a Modelfile instead.
- **Funding.** The $65M Series B [S] raises "open-core drift" risk. That risk is not realized yet: the repo is still MIT [S].

**Notes on llama.cpp `llama-server` (2025–2026):**
- **Router mode.** It now has a multi-model router (`--models-dir`, `--models-preset`, `--models-max`) [V]. That closes much of Ollama's "model management" gap.
- **Hub downloads.** `-hf <repo>` downloads models from Hugging Face [V].
- **Reasoning control.** `--reasoning-format` / `--reasoning-budget` / `--chat-template-kwargs` control thinking [V].
- **Ops features.** It also provides an `--api-key` [V], Prometheus `--metrics` [V], and KV-cache quantization (`--cache-type-k/v`) with flash attention (`-fa`) [V].
- **No telemetry** [U, nothing found in docs].

---

## 2. Recommendations

### 2.1 Default runtime for the Docker Compose stack: **llama.cpp `llama-server`**

Rationale:
1. **License.** MIT, no telemetry, no cloud upsell.
2. **CPU performance and memory.** It is the reference CPU engine and has the smallest footprint, which matters on the Tiny profile.
3. **Structured output and reasoning.** It has the strongest constrained decoding: native JSON-schema via `response_format` and GBNF. Reasoning is split out cleanly (`reasoning_content`), which protects our JSON parsing.
4. **Full control.** We set exact control of `n_ctx`, threads, KV quantization and prompt caching per hardware profile through Compose env/args. Ollama hides several of these.
5. **Ops features.** It has a built-in API key and `/metrics` for our ops story.
6. **Embeddings.** The same image can run a second `llama-server --embeddings` service for the embedder (e.g. a small GGUF embedding model). One runtime then covers chat, embeddings and rerank.
7. **Images.** Official multi-arch images: `server`, `server-cuda`, and others.

Compose layout:
- Services: `llm` (llama-server, model fetched by an init container or `-hf`), `embed` (llama-server `--embeddings`), `api`, and optionally `open-webui`.
- **GPU profile** (`--profile gpu`): swap `llm` to `llama.cpp:server-cuda`, or to **vLLM** for multi-user throughput.
- **`--profile ollama`**: an alternative stack for users who prefer Ollama's model management.

### 2.2 Default for `pip install` users: **Ollama (auto-detected), with any OpenAI-compatible URL accepted**

Rationale:
- pip users already have, or can install, Ollama in one step. Ollama has the largest installed base and the simplest `pull` UX.
- `devops-llm doctor` should probe `localhost:11434` first, then fall back to `localhost:8080` (llama-server), then to an explicit `DEVOPS_LLM_BASE_URL`.
- When we drive Ollama, we **must** pass `num_ctx` (native API) or warn about the 4k default.
- We should also document llama-server and llamafile as the "fully OSS, no telemetry" path.

GPU team servers: **vLLM** is recommended for concurrency (Apache-2.0, xgrammar). SGLang is an alternate. **Do not use TGI**, which is in maintenance mode.

Exclude as defaults:
- **LM Studio**: proprietary.
- **KoboldCpp**: AGPL. It is fine to *connect to*, but don't bundle it.
- **TGI**: maintenance mode.

Support all three via the generic provider.

---

## 3. Provider abstraction: is one `OpenAICompatibleProvider` enough?

**Verdict: yes, for inference, but only with a small per-runtime "dialect" layer plus an optional management interface.** A bare OpenAI client is *not* sufficient, because the parts we depend on most (thinking off, context size, JSON schema) are exactly where runtimes diverge.

### 3.1 Where runtimes diverge

| Concern | llama.cpp | Ollama | vLLM / SGLang | Others |
|---|---|---|---|---|
| Disable thinking (Qwen3.5/3.6) | `chat_template_kwargs: {enable_thinking:false}` (per request or `--chat-template-kwargs`) [V] | `think: false` (native) / `reasoning_effort` on `/v1` [V] | `chat_template_kwargs` in `extra_body` [V: Qwen card] | varies |
| gpt-oss reasoning | `reasoning_effort` [U] | `reasoning_effort` [V] | `reasoning_effort` [V] | — |
| JSON schema | `response_format: {type: json_schema}` + GBNF [V] | native `format: schema`; `/v1` `response_format` [V] | `response_format` / `structured_outputs` (xgrammar) [V] | LM Studio, LocalAI: `response_format` [U] |
| Context size | Server flag `-c` (per process) | **Native `options.num_ctx` only; `/v1` can't set it** [V] | Server flag `--max-model-len` | — |
| Reasoning in response | `reasoning_content` field [V] | `thinking` field (native) [U] | `reasoning_content` with reasoning parser [U] | may be inline `<think>` |
| Model list / pull | `/v1/models`; download via `-hf` at start | `/api/tags`, `/api/pull`, `/api/show` | `/v1/models`; no pull | — |
| Auth | `--api-key` | none built in | `--api-key` | — |

### 3.2 Proposed design

```
LLMProvider (protocol)
  chat(messages, *, schema=None, think=False, max_tokens, temperature, stream) -> ChatResult(text, json, reasoning, usage, timings)
  embed(texts) -> list[vector]
  health() -> Health(model, ctx, runtime, version)

OpenAICompatibleProvider(base_url, api_key, model, dialect: Dialect)
  - uses the official `openai` Python SDK (or httpx) against /v1/chat/completions and /v1/embeddings
  - Dialect = small strategy object mapping our options to request fields:
      LlamaCppDialect, OllamaDialect, VLLMDialect, GenericDialect (strict OpenAI: response_format only, strip <think> post-hoc)
  - auto-detect dialect via probing (/props for llama.cpp, /api/version for Ollama, /version for vLLM) [U: endpoints to confirm]
  - always: strip any reasoning/<think> text, validate JSON with pydantic, one repair retry

ModelManager (optional protocol; only where supported)
  OllamaManager: list (/api/tags), pull (/api/pull, streaming progress), show (/api/show), num_ctx override
  LlamaCppManager: list (/v1/models; router mode), download GGUF from HF (huggingface_hub), set via compose
```

For Ollama, **use the native `/api/chat` for chat as well** inside `OllamaDialect`. That is the only way to set `num_ctx` per request and pass `think: false` reliably. We keep `/v1/embeddings` for symmetry, or `/api/embed`. This is still a thin adapter (about 100 lines), not a separate provider hierarchy.

**Tests:** run a contract test suite against each dialect in CI with a tiny model (e.g. Qwen3.5-0.8B GGUF). Each run checks that thinking is off, that the JSON schema is honored, that `n_ctx` is at least 8k, and that embeddings have the expected dimension.

**Bottom line:**
- Use **one OpenAI-compatible provider** plus **per-runtime dialects** (thinking, schema, context, reasoning-field mapping).
- Add an **optional ModelManager** for Ollama (pull/list/show) and for the llama.cpp/HF download.
- That covers llama.cpp, Ollama, vLLM, SGLang, LM Studio, LocalAI, KoboldCpp, llamafile, Docker Model Runner, Lemonade and Foundry Local with no additional providers.

---

## Sources (all retrieved 2026-11-30)

- llama-server README: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- Ollama OpenAI compatibility: https://docs.ollama.com/api/openai-compatibility
- Ollama structured outputs: https://docs.ollama.com/capabilities/structured-outputs
- Ollama context length: https://docs.ollama.com/context-length
- Ollama license / telemetry / funding (secondary): https://gpuwerk.com/blog/lm-studio-vs-ollama/ and https://aifoss.dev/blog/ollama-65m-series-b-open-source-ai-future-2026/ and https://cloudspress.com/ollama-settings-what-to-change-for-privacy-gpu-context-and-storage and https://sleepingrobots.com/dreams/stop-using-ollama/ and https://en.wikipedia.org/wiki/Ollama
- Exposed Ollama servers: https://mallory.ai/stories/01a21c0e-af81-7fdb-a888-d7d187cc7fdc
- vLLM structured outputs (CPU worker module): https://docs.vllm.ai/en/latest/api/vllm/v1/worker/cpu/structured_outputs/
- vLLM structured decoding blog: https://vllm.ai/blog/struct-decode-intro
- XGrammar: https://pypi.org/project/xgrammar
- Red Hat on vLLM structured outputs: https://developers.redhat.com/articles/2025/06/03/structured-outputs-vllm-guiding-ai-responses
- TGI README (maintenance mode): https://raw.githubusercontent.com/huggingface/text-generation-inference/main/README.md
- TGI docs: https://huggingface.co/docs/text-generation-inference/index
- TGI → vLLM/SGLang migration (secondary): https://www.spheron.network/blog/migrate-tgi-to-vllm-sglang-2026/
- LM Studio free for work: https://lmstudio.ai/blog/free-for-work
- LM Studio app terms: https://lmstudio.ai/app-terms
- llamafile 0.10: https://www.helpnetsecurity.com/2026/03/20/llamafile-0-10-0-released/ and https://phoronix.com/news/Mozilla-AI-Llamafile-0.10 and https://github.com/mozilla-ai/llamafile
- llamafile 0.10.5: https://www.startuphub.ai/news/llamafile-v0-10-5-ships-with-big-local-models
- LocalAI README / docs: https://raw.githubusercontent.com/mudler/LocalAI/HEAD/README.md and https://localai.io/docs/model-compatibility/
- KoboldCpp (secondary): https://www.developersdigest.tech/local-models/runtimes/koboldcpp and https://aiwiki.ai/wiki/koboldcpp
- Docker Model Runner: https://docs.docker.com/ai/model-runner/ and https://docs.docker.com/ai/model-runner/inference-engines/ and https://www.docker.com/blog/docker-model-runner-integrates-vllm/
- Foundry Local: https://github.com/microsoft/Foundry-Local and https://learn.microsoft.com/en-us/azure/ai-foundry/foundry-local/reference/reference-rest and https://devblogs.microsoft.com/foundry/foundry-local-ga/
- Lemonade (AMD): https://amd.com/en/developer/resources/technical-articles/2026/lemonade-for-local-ai.html and https://docs.litellm.ai/docs/providers/lemonade
- Qwen3.5 thinking toggle (chat_template_kwargs): https://huggingface.co/Qwen/Qwen3.5-4B
- gpt-oss reasoning effort: https://recipes.vllm.ai/openai/gpt-oss-20b
