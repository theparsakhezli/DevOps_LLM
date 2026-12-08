# DevOps LLM — Architecture

Status: Phase 0 proposal · Last updated: 2026-11-30
Decisions: [ADR index](../adr/README.md) · Knowledge model: [knowledge-model.md](knowledge-model.md) · Security: [../security/](../security/)

## 1. Design principle

> **Small model + excellent retrieval + excellent knowledge base + strong prompting + citations + deterministic safety**, instead of a huge model with a huge context.

The LLM is a *grounded summariser and formatter*, not a knowledge store. Everything that can be deterministic is deterministic: risk labels, citation validity, grounding checks, confidence and sanitisation.

## 2. Component view

```text
            ┌──────────────┐  ┌───────────────┐  ┌──────────────────────┐
 Interfaces │ CLI (Typer)  │  │ REST /api/v1  │  │ OpenAI façade /v1    │◀── Open WebUI (optional)
            └──────┬───────┘  └──────┬────────┘  └──────────┬───────────┘
                   │ embedded or HTTP │                      │
                   └──────────────────┼──────────────────────┘
                                      ▼
 Core       ┌──────────────────────────────────────────────────────────────┐
 (library)  │ AnswerService                                                │
            │  QueryAnalyzer ─▶ Retriever ─▶ ContextBuilder ─▶ Generator   │
            │                                   │               │         │
            │                                   ▼               ▼         │
            │                         Validator: schema · citations ·      │
            │                         grounding · RiskClassifier ·         │
            │                         Confidence · Sanitizer               │
            └──────┬──────────────────────┬──────────────────────┬────────┘
                   │                      │                      │
 Adapters   ┌──────▼──────┐        ┌──────▼──────┐        ┌──────▼───────┐
            │ KnowledgeStore│      │ Embedder /  │        │ LLMProvider  │──▶ llama-server /
            │ SQLite+FTS5   │      │ Reranker    │        │ (OpenAI-compat│    Ollama / vLLM
            │ + vectors.npy │      │ (ONNX RT)   │        │  + dialects) │
            └──────▲────────┘      └─────────────┘        └──────────────┘
                   │
 Offline    ┌──────┴──────────────────────────────────────────────┐
 pipeline   │ Ingestion: registry → fetch → parse → clean →       │
            │ normalise → chunk → dedup → embed → index → lock    │
            └─────────────────────────────────────────────────────┘
```

### Packages (one Python distribution, `devopsllm`, with internal subpackages)

The brief suggested `apps/` and `packages/` as separate installables. For a Python project at this stage, **one installable package with clear subpackages and optional extras** is simpler to install (`pip install devopsllm`) and to version. Boundaries are enforced with import-linter contracts instead of packaging.

```text
src/devopsllm/
├── core/          # domain types (Chunk, Answer, Command, Citation), config, errors — no I/O deps
├── ingestion/     # registry, fetchers (git/tarball/http), parsers, cleaners, chunker, dedup, pipeline
├── store/         # SQLite schema + migrations, FTS5, vector matrix, knowledge.lock
├── embeddings/    # Embedder/Reranker protocols, ONNX implementations, model manifest
├── retrieval/     # query analyzer, lexical, dense, fusion, rerank, context builder
├── llm/           # LLMProvider protocol, OpenAI-compatible provider, dialects, prompts/
├── answer/        # AnswerService, validation, grounding, confidence, rendering models
├── security/      # risk classifier + rules/, sanitizer, redaction, SSRF guard
├── api/           # FastAPI app: /api/v1 + OpenAI façade /v1
├── cli/           # Typer app + Rich renderers
└── eval/          # DevOpsBench runner, metrics, report generation
```

Optional extras: `devopsllm[api]` (FastAPI/uvicorn), `devopsllm[eval]`, `devopsllm[dev]`. The base install pulls no PyTorch.

## 3. Request flow (`ask`)

1. **Analyse** (< 5 ms, rules): class, software/version hints, quoted error strings, OS from `--context` or the `doctor` cache.
2. **Retrieve** (budget ≤ 500 ms on Small): BM25 top-50 ∥ dense top-50 → metadata filter → RRF → rerank top-25 → select 4–8 chunks with a source-diversity cap and parent expansion.
3. **Early abstain**: if the top rerank score is below the abstain threshold, return "insufficient evidence" plus the nearest sources, *without calling the LLM*. This is cheap and honest.
4. **Generate**: the class-specific system prompt plus chunks wrapped as `<source id="S3" title="…" version="…">…</source>`. The output is constrained to the Answer JSON schema (below). Thinking is off.
5. **Validate**: schema check (one repair retry); drop citations not in the retrieved set; extract commands from the answer and the `commands[]` field; grounding check of each command against cited chunks' `commands`/code blocks; risk-classify each command; compute confidence.
6. **Render**: CLI (Rich), JSON (API), or markdown and SSE (OpenAI façade). Sanitise everything. The renderer adds banners and sources.

### Answer schema (shared by CLI `--json`, API and evaluation)

```json
{
  "answer": "markdown summary with [S1] markers",
  "query_class": "command",
  "commands": [
    {"command": "sudo ss -lntp 'sport = :8080'", "purpose": "...", "platform": ["linux"],
     "risk": {"level": 0, "label": "read-only", "flags": ["privileged"], "rule_ids": ["priv.sudo"]},
     "provenance": "documentation", "citations": ["S1"]}
  ],
  "warnings": [{"text": "...", "origin": "classifier|model|source", "citations": []}],
  "alternatives": ["..."],
  "sources": [{"id": "S1", "title": "...", "url": "...", "source": "man-pages", "version": "6.9",
               "license": "...", "chunk_id": "...", "score": 0.82}],
  "confidence": {"level": "high", "signals": {"rerank_top": 0.82, "agreement": 2, "grounded": 1.0}},
  "abstained": false,
  "timings_ms": {"retrieval": 180, "generation": 5400},
  "model": "qwen3.5-4b-instruct-q4_k_m"
}
```

## 4. Prompting strategy

One shared base prompt sets these rules: answer only from sources; cite `[Sn]`; say when evidence is missing; never invent flags; prefer read-only diagnostics first; mention prerequisites and privileges. A short class-specific section is added (per the project brief, §32):

| Class | Emphasis |
|---|---|
| command | exact command, flags explained, expected output, OS compatibility, risk |
| troubleshooting | symptoms → hypotheses → diagnostic commands (read-only first) → how to interpret → next steps |
| configuration | full minimal config, where it lives, how to validate it (`nginx -t`, `promtool check`), reload vs restart |
| security | threat, attack surface, secure config, mitigations; never "just open the port" |
| architecture | requirements, constraints, options, trade-offs, failure modes, HA/DR, security, cost |
| conceptual | short explanation, then practical pointers |

Prompts live as versioned files in `src/devopsllm/llm/prompts/`. Each prompt change is evaluated on DevOpsBench, and prompt versions are recorded in answer metadata.

## 5. Interfaces

### REST (`/api/v1`)

| Endpoint | Purpose |
|---|---|
| `POST /api/v1/ask` | Body: `{query, mode?: auto/command/troubleshoot/explain/security/architecture, context?: {os, version, platform, software_versions}, filters?: {software, version}, stream?}` → Answer schema |
| `POST /api/v1/search` | No LLM. Ranked chunks with scores and `explain` details |
| `GET /api/v1/sources` / `GET /api/v1/sources/{id}` | Registry plus lock state, licence, counts |
| `GET /api/v1/chunks/{chunk_id}` | Full chunk plus document metadata (backs `devopsllm source N`) |
| `GET /api/v1/knowledge` | Index stats: chunks, sources, embedding model, built_at |
| `GET /api/v1/health` | Liveness plus dependency readiness (store, embedder, LLM) |
| `GET /api/v1/version` | App, schema, prompt and rule-pack versions |

### OpenAI façade (`/v1`)
`GET /v1/models`, `POST /v1/chat/completions` (streaming). Details in [ADR-006](../adr/ADR-006-open-webui-integration.md).

### CLI
`ask` (default) · `search` · `explain` · `troubleshoot` · `source N` · `doctor` · `version` · `ingest [--source X | --all]` · `update [--source X]` · `reindex` · `serve` · `sources` · `offline` · `eval`. See [ADR-007](../adr/ADR-007-cli.md).

## 6. Deployment topology (Docker Compose)

```text
services:
  llm        llama.cpp llama-server (CPU image; `gpu` profile → CUDA image) — internal network only
  api        devopsllm serve — internal network; publishes 127.0.0.1:8080 only if `expose-api` profile is used
  open-webui (profile `webui`) — 127.0.0.1:3000, OPENAI_API_BASE_URLS=http://api:8080/v1, telemetry/RAG/plugins off
volumes:
  models/    GGUF + ONNX files (sha256-verified)
  knowledge/ knowledge.db + vectors.npy + knowledge.lock
```

One-shot jobs: `docker compose run --rm api devopsllm ingest --all`, and `… update`. Hardening: non-root users, `read_only`, `cap_drop: ALL`, `no-new-privileges`, image digests pinned.

## 7. Hardware profiles and resource budget

All figures are **estimates** from the research docs, to be replaced by measurements in Phase 3 and Phase 7.

| Profile | LLM (default) | LLM RAM | Embed + rerank | Store + app | Open WebUI | Total est. |
|---|---|---|---|---|---|---|
| Tiny 2C/4G | Qwen3.5-2B Q4_K_M, 8k ctx | ~1.6–2.0 GB | bge/granite-small + MiniLM-L6 (~150–250 MB) | ~250–500 MB | off (CLI only) | ~2.2–2.8 GB |
| Small 4C/8G | Qwen3.5-4B Q4_K_M, 8k ctx | ~3.0–3.5 GB | same (~250 MB) | ~300–600 MB | optional ~0.4–0.8 GB | ~4–5 GB |
| Medium 8C/16G | Qwen3.5-9B Q4/Q5, 16k | ~6.5–8 GB | 768-d embedder + base reranker (~0.5 GB) | ~0.5–0.8 GB | on | ~9–11 GB |
| GPU | per VRAM (ADR-004) | VRAM | same as Medium | same | on | — |

Latency expectations: retrieval < 500 ms (target, Small profile). Generation on CPU is the dominant cost. A ~400-token answer at the single-digit to low-double-digit tokens/s typical of 2–4B Q4 models on 4 cores (estimate) takes **~15–60 s** on Tiny/Small, so streaming output is mandatory. That is why `search` exists as an instant, LLM-free path.

## 8. Cross-cutting

- **Config:** `config.toml` with env overrides (`DEVOPSLLM_*`), profile presets (`--profile tiny|small|medium|gpu`).
- **Observability:** structured JSON logs (structlog). Per-request timings, token counts, retrieved chunk IDs, model and prompt versions. **No query text by default.** Optional Prometheus `/metrics` on the API. No telemetry.
- **Privacy:** queries stay local. The "last answer" cache sits in the user data dir with mode 0600 and can be turned off. The docs list exactly what leaves the machine (model download, source fetches, optional remote LLM).
- **Version awareness:** filters on `software`/`version`. Answers state the doc version they cite. Multi-version sources (Kubernetes, PostgreSQL) are indexed per version only when a version pack is installed. The default is latest stable.
- **Testing:** unit (parsers, chunker, risk rules, fusion), integration (pipeline on fixture repos, API with a fake LLM), contract (provider dialects against a tiny real model), retrieval regression (recall@k on DevOpsBench-retrieval), security suite, CLI snapshot tests.

## 9. Future extensions the design accommodates

| Feature | Hook already in design |
|---|---|
| Interactive troubleshooting | `ask` accepts `context.pasted_output`; conversation state lives client-side (façade) |
| `analyze nginx.conf / Dockerfile / deployment.yaml / main.tf` | new query class plus deterministic linters (hadolint, kube-linter, tflint, `nginx -t` in sandbox) feeding context |
| Command execution | `Command` objects already carry risk metadata; executor slots in after the validator ([security-model §7](../security/security-model.md)) |
| Knowledge packs | store is two files plus a lock; signed manifest ([threat model](../security/threat-model.md) T8) |
| Cloud providers | just another `OpenAICompatibleProvider` with a "data leaves machine" flag |
