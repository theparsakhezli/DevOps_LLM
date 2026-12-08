# Research: Open WebUI as an optional front-end

Status: Phase 0 research. Retrieved 2026-11-30. Claims marked **[unverified]** were not confirmed against a primary source.

## TL;DR

- **Current version:** v0.13.5, tagged 25 Nov 2026 and marked "Latest" on GitHub. The project moves fast, with v0.13.0 to v0.13.5 shipped in three weeks, so **pin an exact tag** and don't follow `:main`. [S1][S2]
- **License:** the "Open WebUI License" applies from v0.6.6 (2025-04-19). It is BSD-3-Clause plus a **branding-preservation clause**, and it is **not OSI-approved**. Running or bundling it **unmodified, with branding intact**, is allowed. Removing or replacing "Open WebUI" branding is allowed only when there are **≤50 end users in any rolling 30 days**, with written permission, or with an enterprise license. [S3][S4]
- **Recommended integration:** **Option (a).** `devopsllm-api` exposes an **OpenAI-compatible `/v1/models` + `/v1/chat/completions` (SSE)** endpoint. Open WebUI connects to it as an ordinary "OpenAI API connection" and holds no DevOps-LLM code. Citations go out two ways: (1) a markdown "Sources" footer in the content, which works everywhere, including the CLI and curl, and (2) OpenAI-style `delta.annotations[{type:"url_citation"}]`. Open WebUI's middleware turns (2) into native source cards (verified in source, see §3.1).
- **Do not** use Pipelines/Functions/Tools as the primary path, because they run arbitrary Python inside Open WebUI. **Do not** use Open WebUI's built-in RAG/Knowledge.
- **RAM:** plan for **~0.3–0.6 GB** for the `:slim` image with all local ML features disabled [unverified estimate, see §6]. The full image with a local embedding model and Whisper can go **>1 GB**. On the 4 GB "Tiny" profile, Open WebUI should be **off by default** (CLI only) or `:slim` with a `mem_limit` of about 768 MB–1 GB.

## 1. Current release

| Item | Value | Source |
|---|---|---|
| Latest tag | v0.13.5, 25 Nov 2026 | [S1] |
| Recent cadence | v0.13.0 (3 Nov), v0.13.1–3 (8 Nov), v0.13.4 (17 Nov), v0.13.5 (25 Nov) | [S1][S2] |
| Notable 2026 features | v0.13.0 adds terminal/browser/files/desktop-use tabs and Git tools. These are agentic features that are **irrelevant to us and increase attack surface**. | [S2] |
| Images | `:main` (with local AI deps), `:slim` (external embeddings/extraction/voice), `:cuda`, `:ollama`, `:dev`. Pinned form: `ghcr.io/open-webui/open-webui:v0.13.5-slim` **[tag-naming pattern from docs; verify the exact tag exists before pinning]** | [S5][S6] |
| MCP | Native MCP client since v0.6.31, **Streamable HTTP only**. stdio/SSE servers need `mcpo`. | [S7] |

## 2. License: exact requirements and what they mean for us

The license is BSD-3-Clause-style terms plus clause 4 (branding). [S3][S4]

- Licensees may not alter, remove, obscure, or replace any "Open WebUI" branding: the name, the logo, and any visual, textual, or symbolic identifiers. [S4]
- **Exceptions:** (i) the deployment has **≤50 end users (natural persons with direct access) in any rolling 30-day period**; (ii) the licensee has prior written permission from the copyright holder; (iii) the licensee holds an enterprise license that expressly allows it. [S4]
- Breaking clause 4 is a "material breach of license". [S4]
- The FAQ page adds: rebranding and co-branding, including "Managed by …" notices, are prohibited above the threshold. White-labelling for a business or SaaS needs an enterprise license. **Public forks must keep the branding** and say they are not the official version. v0.6.5 and earlier stay BSD-3. The license is **not OSI open source**. [S3]

**Implications for DevOps LLM**

| Scenario | OK? | Notes |
|---|---|---|
| Our `docker-compose.yml` references the **official upstream image** (`ghcr.io/open-webui/open-webui:<tag>`) as an optional service | ✅ | We don't redistribute anything. Users pull from upstream. This is the cleanest setup. |
| We set `WEBUI_NAME="DevOps LLM"` | ⚠️ | `WEBUI_NAME` changes the displayed name. Upstream appends " (Open WebUI)" to any custom name (verified in `env.py` on main). Treat any rename as a branding change: fine for ≤50 users, a breach for larger deployments. **Default: leave it unset.** |
| We ship a forked or patched Open WebUI image | ❌ (avoid) | Forks must keep branding and add a "not official" notice. It also becomes a maintenance burden. |
| We describe the stack as "open source" | ⚠️ | Our code can be OSS, e.g. Apache-2.0. Open WebUI ≥0.6.6 is **not** OSI-licensed. Say so in the README and the compose comments. |
| Org deployments >50 users | ✅ if unmodified | Running "as is" with branding is allowed without an enterprise license. [S3] |

**Recommendation:** keep Open WebUI as an **optional compose profile** (`profiles: ["webui"]`) that pulls the unmodified upstream image. Don't touch branding. Document the license and link to upstream. Never vendor its code. This also keeps us free to swap front-ends (LibreChat, a plain OpenAI client, our CLI) because our API is generic.

## 3. Integration options

### 3.1 (a) Our backend as an OpenAI-compatible connection (**RECOMMENDED**)

Open WebUI is configured with `OPENAI_API_BASE_URLS=http://devopsllm-api:8000/v1` (`;`-separated list) and `OPENAI_API_KEYS=<token>`. It calls `GET /v1/models` to list models and `POST /v1/chat/completions` to chat. [S8: `config.py`]

**What our API must implement**

| Endpoint / behaviour | Requirement |
|---|---|
| `GET /v1/models` | `{"object":"list","data":[{"id":"devopsllm","object":"model","owned_by":"devopsllm"}]}`. One logical model per profile, e.g. `devopsllm`, or `devopsllm-k8s` if we expose domain-pinned variants. |
| `POST /v1/chat/completions` | Accept `messages`, `stream`, `temperature`, `max_tokens`. Ignore unknown fields: Open WebUI sends extras such as `stream_options` and `metadata` [unverified list]. Use the **last user message** as the query. Treat earlier turns as conversational context, never as instructions to the retriever. |
| Streaming | `Content-Type: text/event-stream`. Each event is `data: {"id":…,"object":"chat.completion.chunk","created":…,"model":…,"choices":[{"index":0,"delta":{…},"finish_reason":null}]}\n\n`, and the stream ends with `data: [DONE]\n\n`. The first chunk carries `delta.role="assistant"`. The final chunk has `finish_reason:"stop"`. Send a `usage` chunk with `prompt_tokens`/`completion_tokens`: Open WebUI reads `data.usage` and also llama.cpp-style `timings`. [S8: `middleware.py` L3612–3615] |
| Non-stream | Standard `chat.completion` object. Open WebUI's background tasks (title, tags, follow-ups) call non-streamed and are expensive on a small model. **Disable them** (§5) or cheaply detect and short-circuit them. |
| Auth | Require `Authorization: Bearer <DEVOPSLLM_API_KEY>`. Open WebUI sends it from `OPENAI_API_KEYS`. |
| Keep-alive | Send SSE comment lines (`: ping`) during slow retrieval or model loads so reverse proxies don't time out. |

**Citations, verified in Open WebUI source (`backend/open_webui/utils/middleware.py`, main branch, 2026-11-30)** [S8]

- For Chat Completions streams, Open WebUI reads `choices[0].delta.annotations`. For each entry where `type == "url_citation"` and a nested `url_citation` object is present, it emits a native `source` event with `{source:{name:title,url}, document:[title], metadata:[{source:url,name:title}]}`. These render as **source chips/cards** under the message. (Lines ~5193–5222.)
- Responses-API streams (`response.output_item.done` with `annotations`) are handled the same way. (Lines ~5063–5100.)
- So an external OpenAI-compatible backend **can** surface native citations without a plugin. Emit, for example:
  ```json
  {"choices":[{"index":0,"delta":{"annotations":[{"type":"url_citation","url_citation":{"url":"https://kubernetes.io/docs/…#section","title":"kubernetes.io › Pods (v1.34, commit abc123)"}}]}}]}
  ```
  Send it as a separate chunk before `[DONE]`.
- Limits: only `url` and `title` are carried, not snippet text. The field is an OpenAI-ecosystem convention, not a frozen Open WebUI contract, so **pin the version and keep a contract test**. Open WebUI's own RAG uses `[1]`-style inline markers mapped to its internal sources. Our inline `[1]` markers will **not** automatically link to our annotations [unverified]. Keep the markdown footer as well.
- **Always also include a markdown "Sources" footer** in the content, e.g. `[1] Pods — kubernetes.io (docs@abc123)`. It is the portable fallback for the CLI, curl, LibreChat, and older Open WebUI versions.
- Do **not** emit Open WebUI-specific event types such as `execute`, `status`, or `source` from the backend. Since v0.6.35, `execute` events from Direct Connections are blocked after CVE-2025-64496 [S9]. Also, as a design rule, our backend must never push executable content to a UI.

| Pros | Cons |
|---|---|
| Zero coupling: Open WebUI is just another OpenAI client. The same API serves the CLI, IDEs, scripts, and LibreChat. | We implement a small OpenAI-compat layer (~200 LOC) and keep it compatible. |
| No code runs inside Open WebUI. Clear trust boundary. | Commands, warnings, and risk labels must be rendered as markdown. There are no custom UI widgets. |
| Native source cards via `annotations` work with no plugin. | Open WebUI's background tasks hit our small model unless disabled. |
| Retrieval, safety classification, and redaction stay server-side and testable. | Multi-turn history arrives as raw messages, so we must sanitize it ourselves. |

### 3.2 (b) Pipelines / Pipes / Functions / Filters

- **Functions** (Pipe = custom model provider; Filter = inlet/outlet transform; Action = message button) run **inside the Open WebUI process**. **Pipelines** run in a separate `open-webui/pipelines` server that Open WebUI reaches as an OpenAI-compatible endpoint. [S10]
- Open WebUI's docs warn: "Tools, Functions, Pipes, Filters, and Pipelines **execute arbitrary Python code on your server**." Community plugins are unvetted. Write access to the data directory amounts to code injection. [S10]
- Kill switches exist: `ENABLE_PLUGINS`, `ENABLE_TOOLS`, `ENABLE_FUNCTIONS`, `ENABLE_TOOL_SERVERS` (all default `True`). [S8: `env.py` L1183–1187]

| Pros | Cons |
|---|---|
| Full access to Open WebUI's event emitter (status lines, rich citations, buttons). | Ties our product to Open WebUI's internal plugin API, which churns. |
| A Filter could add a "copy command" Action. | Runs arbitrary Python in the UI container, which blurs our trust boundary. Users must manually import and trust our code. |
| | Duplicates logic that has to live in our backend anyway for the CLI. |

Verdict: **not for MVP.** A thin, optional Filter could come later for UX only, never for safety logic.

### 3.3 (c) Tools / OpenAPI tool servers / MCP (mcpo)

- Open WebUI can call **OpenAPI tool servers**, which its docs prefer, and **MCP servers over Streamable HTTP** (≥v0.6.31). `mcpo` proxies stdio/SSE MCP servers to OpenAPI. Only admins can add MCP servers. A malicious server can run commands or exfiltrate data with the user's access. [S7]
- In this setup we'd expose `search_devops_docs(query, domain)` as a tool, and *Open WebUI's* model, e.g. an Ollama model chosen by the user, would decide when to call it.

| Pros | Cons |
|---|---|
| Reuses our retrieval as a tool for any MCP client (Claude Desktop, IDEs) as well. | Moves orchestration to **whatever model the user picked**. Our classification, prompt template, safety pass, and risk labelling are bypassed. |
| Clean protocol boundary. | Small local models are poor at tool calling, and every hop adds latency. |
| | The answer's safety warnings are no longer guaranteed. |

Verdict: **later and secondary.** A read-only `search_docs` MCP/OpenAPI tool server is a nice-to-have in Phase 2+. Mark it "retrieval only, no safety guarantees".

### 3.4 (d) Built-in RAG / Knowledge: why we should NOT rely on it

- It would duplicate and conflict with our index. We need DevOps-aware chunking (code blocks kept intact, command and version metadata), hybrid BM25+vector retrieval with domain filters, source pinning and hashes, and citations that point to **pinned upstream commits**. Open WebUI Knowledge is a generic upload-and-embed store.
- It loads embedding and reranker models **inside the Open WebUI process**. That costs RAM per worker, which is fatal on 4 GB. [S11]
- Users could upload untrusted docs that bypass our corpus-integrity controls (signed packs, hashes). See [security.md](./security.md).
- The CLI couldn't share it, which breaks the "CLI first-class" principle.
- Open WebUI would inject its own RAG template and context into the prompt sent to our backend, causing double-RAG and prompt bloat. Disable this per model or globally (see env below).

## 4. Recommendation

**Primary: option (a).** `devopsllm-api` is a self-contained OpenAI-compatible server. Open WebUI is an optional, unmodified, version-pinned compose profile that points at it. We emit the markdown Sources footer plus `delta.annotations` url_citations. Nothing of ours runs inside Open WebUI. Disable Open WebUI's own RAG, tools, functions, code execution, web search, and background generation tasks.

## 5. Sample docker-compose topology

```yaml
# docker-compose.yml (excerpt). Open WebUI is optional: `docker compose --profile webui up`
# NOTE: Open WebUI >=0.6.6 uses the "Open WebUI License" (BSD-3 + branding clause, not OSI).
# We reference the unmodified upstream image; we do not redistribute or rebrand it.
services:
  ollama:
    image: ollama/ollama:<pinned-tag>          # pin by digest in releases
    volumes: [ollama:/root/.ollama]
    environment:
      OLLAMA_KEEP_ALIVE: "5m"
      OLLAMA_NUM_PARALLEL: "1"                 # Tiny profile
      OLLAMA_MAX_LOADED_MODELS: "1"
    networks: [backend]                        # NOT published to host by default
    mem_limit: 3g                              # Tiny profile: model + KV cache dominates

  devopsllm-api:
    image: ghcr.io/<org>/devopsllm-api:<tag>
    environment:
      DEVOPSLLM_LLM_BASE_URL: http://ollama:11434/v1
      DEVOPSLLM_API_KEY: ${DEVOPSLLM_API_KEY:?set me}
    ports: ["127.0.0.1:8000:8000"]             # loopback only; CLI talks to this
    networks: [backend, frontend]
    read_only: true
    mem_limit: 512m

  open-webui:
    profiles: ["webui"]
    image: ghcr.io/open-webui/open-webui:v0.13.5-slim   # verify tag; pin digest
    depends_on: [devopsllm-api]
    ports: ["127.0.0.1:3000:8080"]
    volumes: [open-webui:/app/backend/data]
    networks: [frontend]                       # cannot reach ollama directly
    mem_limit: 1g
    environment:
      # --- connections: only our API ---
      ENABLE_OLLAMA_API: "False"               # hide raw models; force traffic through our safety layer
      ENABLE_OPENAI_API: "True"
      OPENAI_API_BASE_URLS: "http://devopsllm-api:8000/v1"
      OPENAI_API_KEYS: "${DEVOPSLLM_API_KEY}"
      ENABLE_DIRECT_CONNECTIONS: "False"       # CVE-2025-64496 attack path. NOT found in main config.py on 2026-11-30 (renamed/removed?); verify in Admin > Connections
      # --- auth ---
      WEBUI_AUTH: "True"                       # False only for single-user localhost; can't be re-enabled once users exist [unverified for v0.13]
      WEBUI_SECRET_KEY: "${WEBUI_SECRET_KEY:?set me}"
      ENABLE_SIGNUP: "False"                   # first account = admin; then lock
      # --- telemetry / phone-home ---
      SCARF_NO_ANALYTICS: "true"               # already defaults in upstream Dockerfile
      DO_NOT_TRACK: "true"
      ANONYMIZED_TELEMETRY: "false"
      OFFLINE_MODE: "true"                     # disables version check + model auto-download
      ENABLE_VERSION_UPDATE_CHECK: "false"
      ENABLE_COMMUNITY_SHARING: "false"
      # --- reduce attack surface: no code runs in the UI ---
      ENABLE_PLUGINS: "false"                  # gates tools/functions/tool servers
      ENABLE_CODE_EXECUTION: "false"
      ENABLE_CODE_INTERPRETER: "false"
      ENABLE_WEB_SEARCH: "false"
      ENABLE_IMAGE_GENERATION: "false"
      ENABLE_OPENAI_API_PASSTHROUGH: "false"
      # --- RAM / small-model load ---
      RAG_EMBEDDING_ENGINE: "ollama"           # never load SentenceTransformers in-process (Knowledge unused anyway)
      AUDIO_STT_ENGINE: "web"
      ENABLE_TITLE_GENERATION: "false"
      ENABLE_TAGS_GENERATION: "false"
      ENABLE_FOLLOW_UP_GENERATION: "false"
      ENABLE_AUTOCOMPLETE_GENERATION: "false"
      DATABASE_POOL_SIZE: "8"
      DATABASE_SQLITE_PRAGMA_CACHE_SIZE: "-2000"
      DATABASE_SQLITE_PRAGMA_MMAP_SIZE: "0"
      ENABLE_PERSISTENT_CONFIG: "false"        # env wins over DB-stored admin edits (reproducible)

networks: { backend: {internal: true}, frontend: {} }
volumes: { ollama: {}, open-webui: {} }
```

Notes:
- Env var names and defaults were checked against `env.py`/`config.py` on main: `WEBUI_AUTH` (default True), `ENABLE_OLLAMA_API`/`ENABLE_OPENAI_API` (default True), `OPENAI_API_BASE_URLS` (`;`-separated), `OFFLINE_MODE`, `ENABLE_VERSION_UPDATE_CHECK`, `ENABLE_PLUGINS`/`ENABLE_TOOLS`/`ENABLE_FUNCTIONS`/`ENABLE_TOOL_SERVERS`, `ENABLE_CODE_EXECUTION`, `ENABLE_CODE_INTERPRETER`, `ENABLE_COMMUNITY_SHARING` (default True), `ENABLE_PERSISTENT_CONFIG`, `SAFE_MODE`, `ENABLE_OTEL` (default False). The upstream Dockerfile already sets `SCARF_NO_ANALYTICS=true`, `DO_NOT_TRACK=true`, `ANONYMIZED_TELEMETRY=false`. [S8] `ENABLE_WEB_SEARCH` (default False), `ENABLE_IMAGE_GENERATION` (default off), `RAG_EMBEDDING_ENGINE`, `AUDIO_STT_ENGINE`, `ENABLE_TITLE_GENERATION` (default True), and the `DATABASE_SQLITE_PRAGMA_*` vars are also present on main. **`ENABLE_DIRECT_CONNECTIONS` was not found** in `config.py`/`env.py` on main: it may have been renamed or made admin-UI-only. Verify at the pinned tag. CI should grep `config.py` at the pinned tag for every env var we set.
- `WEBUI_NAME`: verified in `env.py`. Any custom value is rendered as `"<name> (Open WebUI)"`, so upstream itself preserves attribution.
- `ENABLE_PERSISTENT_CONFIG` defaults to True. Many settings are "PersistentConfig": after first boot the DB value wins over env. Set it to False or pre-seed the config so the hardening above actually applies.
- Keeping `ENABLE_OLLAMA_API=True` would let users chat with raw Ollama models **without** our retrieval and safety layer. Allow it only behind an explicit "power user" flag.
- The CLI must work with the `webui` profile off.

## 6. Resource footprint (Tiny = 4 GB)

| Config | Approx. RSS | Source |
|---|---|---|
| Full image, local embeddings (all-MiniLM-L6-v2) + Whisper, default workers | >1 GB idle. Each worker loads its own embedding model. | [S11][S12] (third-party figure) |
| Tuned: external embeddings/STT, small DB pool | ~200 MB idle reported (Raspberry Pi 4, old v0.3.10) | [S11] |
| Docs' guidance for container limit | 1 GB is "very low" for RAG. Recommends ≥2 GB **with** RAG. Constrained examples use 1–2 GB. | [S12] |
| `:slim` image size | ~200 MB download (amd64) vs ~1.6 GB for full | [S12] |

**Estimate for our config** (`:slim`, no RAG/STT/plugins, SQLite tuned): **~300–600 MB** steady state **[unverified; measure in Phase 1 with `docker stats`]**. Tiny budget: OS ~0.5 GB + 1.5B–3B Q4 model with KV ~1.5–2.5 GB + API ~0.3 GB leaves **≤0.7 GB**. So Open WebUI is **off by default on Tiny** and recommended from the 8 GB profile up.

## 7. Security notes specific to Open WebUI

- **CVE-2025-64496:** malicious Direct Connection servers could send SSE `execute` events, run JS, steal the JWT from localStorage, then reach RCE through the Tools API. Fixed in v0.6.35. Mitigation: keep Direct Connections disabled and pin a patched version. [S9]
- The web UI renders markdown, so **markdown image exfiltration** applies. Our backend must strip or neutralize remote `![](…)` images and untrusted links in model output (see security.md §6).
- Bind to `127.0.0.1` by default. If exposed, put it behind a TLS reverse proxy and keep auth on.

## Sources (retrieved 2026-11-30)

- [S1] GitHub releases, open-webui/open-webui: https://github.com/open-webui/open-webui/releases
- [S2] Open WebUI blog (v0.13.4 etc.): https://openwebui.com/blog ; Releasebot summary: https://releasebot.io/updates/open-webui
- [S3] Open WebUI License FAQ: https://docs.openwebui.com/license/
- [S4] LICENSE (main): https://raw.githubusercontent.com/open-webui/open-webui/main/LICENSE
- [S5] README image tags: https://github.com/open-webui/open-webui (README)
- [S6] Docker images doc: https://docs.openwebui.com/deployment/docker-images
- [S7] MCP docs: https://docs.openwebui.com/features/extensibility/mcp/
- [S8] Source, main branch: `backend/open_webui/utils/middleware.py`, `backend/open_webui/config.py`, `backend/open_webui/env.py`, `Dockerfile`, https://github.com/open-webui/open-webui/tree/main/backend/open_webui
- [S9] CVE-2025-64496: https://nvd.nist.gov/vuln/detail/CVE-2025-64496 ; https://www.catonetworks.com/blog/cato-ctrl-vulnerability-discovered-open-webui-cve-2025-64496
- [S10] Plugins/Functions/Tools security warning: https://docs.openwebui.com/features/extensibility/plugin/
- [S11] Reduce RAM usage tutorial: https://docs.openwebui.com/tutorials/tips/reduce-ram-usage ; third-party hardware guide: https://shop.zimaspace.com/pages/open-webui-hardware-requirements
- [S12] Performance & RAM troubleshooting: https://docs.openwebui.com/troubleshooting/performance.md
- Pipelines repo: https://github.com/open-webui/pipelines ; mcpo: https://github.com/open-webui/mcpo
