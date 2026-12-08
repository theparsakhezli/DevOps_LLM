# ADR-006: Open WebUI integration via an OpenAI-compatible façade

- Status: Accepted (Phase 0)
- Date: 2026-11-30
- Research: [../research/open-webui.md](../research/open-webui.md)

## Context

Open WebUI is the requested web interface, but it must stay optional and loosely coupled. Its plugin systems (Pipelines, Functions, Tools) execute arbitrary Python inside Open WebUI. Its built-in RAG/Knowledge would duplicate our index and bypass our safety layer. Since v0.6.6 (April 2025) its licence is BSD-3 plus a **branding clause**: it is not OSI open source, and the "Open WebUI" branding may not be removed or altered above 50 users per rolling 30 days without permission or an enterprise licence.

## Decision

1. DevOps LLM exposes an **OpenAI-compatible façade**: `GET /v1/models` lists virtual models such as `devopsllm`, `devopsllm-troubleshoot` and `devopsllm-security`, and `POST /v1/chat/completions` supports SSE streaming. The façade runs the full pipeline (classify → retrieve → generate → validate → risk-classify → sanitise) and renders the result as markdown.
2. Open WebUI connects to it as a plain **OpenAI API connection** (`OPENAI_API_BASE_URLS=http://api:8080/v1`). None of our code runs inside Open WebUI.
3. Citations are emitted twice: as streamed `delta.annotations` with `url_citation` entries, which Open WebUI renders as native source cards per its source code, **and** as a markdown "Sources" footer that works in any client.
4. In Compose, Open WebUI is an **opt-in profile** (`docker compose --profile webui up -d`), bound to 127.0.0.1. It is pinned to an exact tag, and these are disabled: its own Ollama connection, its RAG, code execution, plugins, telemetry, and title/tag auto-generation. `ENABLE_PERSISTENT_CONFIG=false` is set so env settings apply after first boot. It is off by default on the Tiny profile because of RAM.
5. We use the **unmodified upstream image**, never fork or rebrand it, and the README states that Open WebUI is not OSI-licensed.

## Rejected

- **Pipelines/Functions:** arbitrary-code plugins, and they couple our logic to Open WebUI internals.
- **Tools / OpenAPI / MCP:** let the user-chosen model orchestrate retrieval and bypass our risk layer. A read-only `search_docs` tool may come later.
- **Open WebUI Knowledge:** duplicate index, heavy memory use, and no provenance or licence metadata.

## Consequences

- Any OpenAI-compatible client works, not just Open WebUI (LibreChat, Continue, curl).
- Chat history lives in Open WebUI's database, not ours. This is documented in the privacy notes.

## Implementation notes (2026-12-08)

- **The façade is built** (`src/devopsllm/api/server.py`, started with `devopsllm serve`) on the standard library alone, with no web framework, to keep the dependency and supply-chain surface minimal. It provides `/v1/models` (one model, `devopsllm`) and `/v1/chat/completions` (streaming with SSE keepalives while the CPU generates, plus `url_citation` annotations), along with `/api/v1/ask|search|health`.
- **Topology on Windows/macOS:** the API runs natively on `127.0.0.1:8484`, and Open WebUI runs in Docker and reaches it through `host.docker.internal`. We verified that Docker Desktop forwards that name to host loopback, so nothing is exposed on the LAN.
- **Open WebUI is pinned to `v0.13.5-slim` by digest**, not to v0.14.0 (released a day earlier, too new). Every environment variable in `deploy/openwebui/docker-compose.yml` was verified against the source inside the image. `ENABLE_DIRECT_CONNECTIONS` exists in this version. CORS is restricted (the default is `*`).
- **Open WebUI's background "### Task:" prompts** are disabled by environment variables and also short-circuited by the API, so they never reach the model.
- **Verified end to end:** Open WebUI lists exactly one model; a question returned the rendered answer, risk and provenance badges, sources, and 2 source annotations in 113 s on a memory-starved machine. Open WebUI used ~330 MB of RAM.
- **Known gaps:**
  - commands that appear only in the answer prose are not risk-labelled;
  - confidence calibration is weak (the model often reports insufficient evidence on good answers);
  - no Docker image for DevOps LLM itself yet, so the API runs natively.
