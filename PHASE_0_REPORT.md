# DevOps LLM — Phase 0 Report

Date: 2026-11-30 · Status: **Phase 0 complete and approved (2026-11-30); Phase 1 in progress**

Research facts carry their source URLs in `docs/research/*.md` (retrieved 2026-11-30, with unverified claims marked). This report summarises those findings and records the decisions. **Every latency and RAM figure here is an estimate until measured in Phases 1–3.**

---

## 1. Executive summary

DevOps LLM is feasible on commodity hardware. Local RAG with citations is already a commodity, though. Open WebUI's Knowledge feature, AnythingLLM, Kotaemon and PrivateGPT all do it, and loading DevOps docs into Open WebUI would probably cover a good part of a naive MVP (judgement, not measurement). **The project is only worth building if it differs from those tools on five points:**

1. a **curated, licence-clean, versioned DevOps corpus** with per-chunk provenance;
2. a **deterministic, parser-based command-risk layer** the LLM cannot override;
3. **command-level grounding**: every suggested command is checked against cited documentation and labelled *documentation* or *inference*;
4. **single-shot answers sized for 2–9B models**, with no dependence on tool calling;
5. a **published DevOps benchmark (DevOpsBench)** that measures dangerous-command rate and citation correctness. Our research found no existing benchmark that measures these.

Recommended stack:

- **Language and interfaces:** Python, with a Typer/Rich CLI and a FastAPI API that adds an OpenAI-compatible façade for Open WebUI.
- **Storage and search:** a single SQLite file holding documents and the FTS5 BM25 index, plus exact in-memory vector search.
- **Embeddings and reranking:** granite-embedding-small-r2 (fallback bge-small-en-v1.5) and a MiniLM cross-encoder reranker, both on ONNX Runtime with no PyTorch.
- **Generation:** llama.cpp `llama-server` (Ollama auto-detected for pip users) running Apache-licensed Qwen3.5 2B/4B/9B models, selected by hardware profile.
- **Licences:** Apache-2.0 for our code; we ship ingestion recipes, not third-party content.

## 2. Problem definition

DevOps engineers need **correct, safe, version-appropriate commands with context**: what a command does, what can go wrong, and where it is documented. Current options fall short in different ways:

- General chat LLMs hallucinate flags and rarely cite sources.
- Natural-language-to-shell tools are moving toward autonomous execution.
- Documentation sites are fragmented.
- Cloud assistants send internal hostnames, logs and sometimes secrets off the machine.

Constraints:

- Runs on a 2 CPU / 4 GB VPS and up.
- Works offline after setup.
- Never executes commands in the MVP.
- Never fabricates sources.

## 3. Existing solutions (detail: [competitive-analysis.md](docs/research/competitive-analysis.md))

| Category | Examples | Relation to us |
|---|---|---|
| Natural-language-to-shell / terminal agents | Copilot CLI (local models since 2026-04; `gh copilot` archived 2025-10), Warp (client AGPL since 2026-04), ShellGPT, aichat, Butterfish, Kiro CLI (ex-Amazon Q, closed) | Generate or execute commands. No curated knowledge base, no citations. Trend is toward agents that execute. |
| Local RAG platforms | Open WebUI Knowledge, AnythingLLM, Kotaemon, PrivateGPT, RAGFlow, Onyx, Khoj | Generic. Do retrieval and citations well, but have no DevOps corpus, command safety or command grounding. **Biggest duplicate risk.** |
| Cluster diagnosis | k8sgpt, kubectl-ai, HolmesGPT (CNCF Sandbox), Robusta | Live-cluster tooling. Complementary, and could consume our API. |
| Cheat sheets | tldr / tealdeer, cheat.sh, navi, explainshell | Static and trustworthy, but not conversational. tldr is one of our sources. |
| **Closest analogue** | **Red Hat RHEL command-line assistant, offline preview** (Phi-4-mini on CPU, local RAG over RHEL docs, advisory) | Validates the concept. RHEL-only, proprietary, subscription-gated, preview, citations not documented. |
| "DevOpsGPT" projects and HF fine-tunes | kuafuai/DevOpsGPT (code generation, dormant), hobby fine-tunes | No well-evaluated small DevOps model exists. |

## 4. Competitive analysis: where we differ

| Capability | Generic local RAG | NL→shell tools | RHEL assistant | **DevOps LLM** |
|---|---|---|---|---|
| Curated DevOps corpus, licence-tracked | ✗ (bring your own) | ✗ | RHEL only | ✓ multi-vendor, per-chunk licence |
| Citations per command | partial (per answer) | ✗ | not documented | ✓ + grounding check |
| Deterministic risk classifier | ✗ | varies (often regex or blocklist) | not documented | ✓ AST-based, rule-tested |
| Fully offline on 4 GB | partly | mostly no | 8 GB | ✓ Tiny profile |
| Open source | mixed (Open WebUI non-OSI) | mixed | ✗ | ✓ Apache-2.0 |
| Benchmarked on DevOps safety | ✗ | ✗ | ✗ | ✓ DevOpsBench |

Distribution strategy: the OpenAI-compatible façade, plus a later **read-only MCP `search_docs` tool**, turns bigger agents (Copilot CLI, HolmesGPT, Claude Code and others) into channels that bring users to us, not competitors.

## 5. Recommended architecture ([architecture.md](docs/architecture/architecture.md))

```text
CLI ─┐                    ┌─ QueryAnalyzer (rules) ─ Retriever: BM25(FTS5) ∥ dense(numpy) → RRF → rerank
API ─┼─▶ AnswerService ──▶│  ContextBuilder (4–8 chunks, [S#] ids, parent expansion, early abstain)
/v1 ─┘   (one library)    │  Generator: LLMProvider(OpenAI-compatible + dialects) → JSON-schema answer
 ▲                        └─ Validator: citations · command grounding · RiskClassifier · confidence · sanitiser
Open WebUI (optional)        Store: knowledge.db (SQLite+FTS5) + vectors.npy + knowledge.lock
                             Offline ingestion: registry → fetch → parse → normalise → chunk → dedup → embed → index
```

The project is a single Python package (`src/devopsllm/{core,ingestion,store,embeddings,retrieval,llm,answer,security,api,cli,eval}`) with import-linter boundaries. It replaces the brief's multi-package `apps/` + `packages/` layout, which only adds packaging overhead at this stage.

## 6. Data strategy ([data-sources.md](docs/research/data-sources.md), [knowledge-model.md](docs/architecture/knowledge-model.md))

- **Fetch order:** git clone → release tarball → official dump → HTTP crawl. A crawl must obey robots.txt (RFC 9309) and the site's terms, run at ≤ 1 req/s, and use conditional requests. Every source is pinned to a commit or sha256 in `knowledge.lock`.
- **MVP sources:** local man pages (local-only), tldr-pages, Docker, Kubernetes, Helm, PostgreSQL, nginx, Traefik, Prometheus, OpenTofu, GitHub Actions docs, OpenSSH, systemd, OWASP Cheat Sheets, NIST SP 800-123/190, and Git docs (local-only).
- **Knowledge representation:** a normalised document AST feeds structure-aware chunking.
  - **Code blocks are atomic.**
  - Man pages are split by section and option group.
  - Each chunk gets a deterministic header: source › heading path (software version).
  - Each chunk is tagged with its commands, code languages, warnings and a requires-root flag.
- **Dedup and updates:** exact hash plus MinHash near-duplicate detection. Updates are incremental, driven by `git diff` and content hashes, so unchanged chunks are never re-embedded.

## 7. Legal / licensing ([licensing.md](docs/research/licensing.md), ADR-009, ADR-010)

- **Code:** Apache-2.0 with DCO. Apache-2.0 beats MIT here on the patent grant, the NOTICE mechanism and CNCF/ML norms.
- **Content:** we ship **recipes, not content**. Local-only sources (installed man pages, git docs) are never redistributed. Optional prebuilt packs come later, after legal review, segregated by licence family (permissive / MPL+LGPL / CC-BY-SA), each with LICENSE, NOTICE and a manifest.
- **Excluded sources:**

  | Source | Licence / reason |
  |---|---|
  | Redis docs | CC-BY-NC-SA |
  | MongoDB docs | CC-BY-NC-SA |
  | CIS Benchmarks | NC-SA plus extra terms |
  | Google SRE books | NC-ND |
  | Terraform docs | BUSL-1.1 (OpenTofu used instead) |
  | MySQL manual | proprietary |
  | Caddy docs | all rights reserved |
  | Stack Overflow dumps | agreement prohibits LLM use |
  | AWS docs | site terms forbid robots |

- **Needs legal review (⚠):** nginx site text scope, MPL and LGPL docs in packs, whether an embedded index counts as an "adaptation", Open WebUI's branding clause if we ever go beyond unmodified-image use.
- **Models:** default models must be Apache-2.0 or MIT. Llama, earlier Gemma terms, LFM (revenue cap) and Nemotron may be user-selected but are never defaults.

## 8. Model comparison ([models.md](docs/research/models.md))

| Profile | Default (Proposed) | Alternates | Notes |
|---|---|---|---|
| Tiny 2C/4G | Qwen3.5-2B Q4_K_M, 8k | Granite 4.1-3B; Qwen3.5-0.8B Q8 | Apache-2.0, thinking off |
| Small 4C/8G | Qwen3.5-4B Q4_K_M, 8k | Granite 4.1-8B Q4; Gemma 4 E4B (Apache-2.0) | IFEval ~90 (vendor-reported) |
| Medium 8C/16G | Qwen3.5-9B Q4/Q5, 16k | Granite 4.1-8B Q5/Q8; gpt-oss-20b (low effort) | |
| GPU | 8 GB: Qwen3.5-9B · 16 GB: gpt-oss-20b · 24 GB: Qwen3.6-35B-A3B | Gemma 4 26B-A4B | |

These are **leaderboard-informed hypotheses**. Phase 3 benchmarks at least 3 models per profile on DevOpsBench, scoring correctness, grounding, JSON validity and dangerous-command rate per GB of RAM. Thinking is off by default for latency.

## 9. Embedding comparison ([embeddings.md](docs/research/embeddings.md))

| Profile | Embedder | Reranker |
|---|---|---|
| Tiny/Small | granite-embedding-small-english-r2 (47M, 384-d, 8k ctx, Apache-2.0; CoIR 53.4 vs 45.8 for bge-small, vendor-reported) → fallback bge-small-en-v1.5 (MIT) | ms-marco-MiniLM-L-6-v2 (ONNX), top 20–30, time-boxed |
| Medium/GPU | granite-embedding-english-r2 / gte-modernbert-base (768-d) | gte-reranker-modernbert-base / bge-reranker-base; opt-in quality mode: bge-reranker-v2-m3 / Qwen3-Reranker-0.6B |

The runtime is ONNX Runtime with no PyTorch. Excluded for licence reasons: EmbeddingGemma (Gemma terms) and jina v3+ (non-commercial).

## 10. Vector database comparison ([vector-databases.md](docs/research/vector-databases.md), ADR-002)

| Option | Verdict |
|---|---|
| **SQLite + FTS5 + numpy exact search** | **Chosen.** Zero services, two files, exact recall. About 5–30 ms per query at 100k×384 (estimated). |
| usearch HNSW | scale-up beyond ~500k chunks |
| LanceDB | embedded alternative |
| Qdrant / pgvector | team or server deployments |
| sqlite-vec | optional; pre-1.0, ANN alpha |
| Chroma / Milvus / FAISS | unnecessary weight at our scale |
| sqlite-vss / DuckDB VSS / ParadeDB | unmaintained / experimental persistence / AGPL |

## 11. Inference runtime comparison ([inference-runtimes.md](docs/research/inference-runtimes.md), ADR-004)

| Runtime | Licence | Role |
|---|---|---|
| **llama.cpp llama-server** | MIT | **Compose default.** Best CPU performance, JSON-schema enforcement, API key support, `/metrics`, no telemetry. |
| **Ollama** | MIT | **pip-user default (auto-detect).** Must set `num_ctx`: its context default is small and silently truncates RAG prompts. No built-in auth. |
| vLLM / SGLang | Apache-2.0 | GPU / multi-user profile |
| TGI | — | maintenance mode; not used |
| LM Studio / KoboldCpp | proprietary / AGPL | not bundled; usable via generic OpenAI URL |

Abstraction: one `OpenAICompatibleProvider` with small **dialect shims** for thinking-off, schema output, context size and reasoning field, plus an optional `ModelManager`. Each dialect gets contract tests in CI.

## 12. Open WebUI integration strategy ([open-webui.md](docs/research/open-webui.md), ADR-006)

- **How it connects:** our API exposes `/v1/models` and `/v1/chat/completions` with SSE streaming. Open WebUI uses it as a plain OpenAI connection, and none of our code runs inside Open WebUI.
- **Citations:** sent as streamed `url_citation` annotations, which Open WebUI renders as native source cards, plus a markdown Sources footer for every other client.
- **Deployment:** an opt-in Compose profile bound to localhost and pinned to an exact tag (latest is v0.13.5, 2026-11-25). Its RAG, plugins, code execution, telemetry and Ollama connection are disabled, with `ENABLE_PERSISTENT_CONFIG=false`.
- **Tiny profile:** Open WebUI is off by default because of RAM (estimated 0.3–0.6 GB for a tuned slim image; unmeasured).
- **Licence:** BSD-3 plus a branding clause, not OSI. We use the unmodified image, never fork or rebrand it, and disclose this in the README.

## 13. Security threat model ([threat-model.md](docs/security/threat-model.md), [security-model.md](docs/security/security-model.md))

Top MVP controls:

1. **Deterministic risk classifier.**
   - Pipeline: tree-sitter-bash parse → argv normalisation (unwrap sudo/env/xargs/`sh -c`) → YAML rule pack.
   - Effect levels: read-only / modifies / destructive / irreversible.
   - Flags: privileged, network-exposure, security-weakening, remote-code, secret-exposure, connectivity-risk, cluster-wide, history-rewrite, resource-exhaustion, unknown.
   - Escalators (raise the level): force/recursive flags, root-like or empty-variable paths, production contexts.
   - The renderer produces the banners; the model cannot suppress them.
2. **Citation validation and command grounding.** Fabricated citations are structurally impossible. Ungrounded commands are labelled *inference*.
3. **Retrieved context is treated as data**, not instructions. Retrieval uses curated sources only, and ingestion runs injection and hidden-text heuristics.
4. **Corpus integrity:** pinned commits, content hashes, signed pack manifests and update diff reports. Published poisoning research (PoisonedRAG) reports high attack success from a few planted passages.
5. **Output sanitisation:** ANSI/OSC/bidi/zero-width characters stripped in the CLI, and remote markdown images and links neutralised.
6. **Model supply chain:** GGUF and safetensors only, sha256-pinned, runtime version pinned, non-root.
7. **No query logging by default**, secret redaction, no telemetry.
8. **Loopback binding plus a bearer token**, internal Compose networks, hardened containers, an SSRF guard in fetchers.

Future command execution needs a policy engine, a sandbox (bubblewrap/nsjail/rootless container), per-invocation approval, an audit log, and never root (ADR-008, security-model §7).

## 14. MVP scope ([mvp.md](docs/architecture/mvp.md))

**In scope:**

- ingestion of 16 sources, with incremental updates;
- hybrid retrieval, `search --explain`;
- generation through three runtime dialects;
- validation layer;
- CLI: `ask`/`search`/`explain`/`troubleshoot`/`source`/`sources`/`doctor`/`version`/`ingest`/`update`/`reindex`/`serve`;
- REST and OpenAI façade;
- pip and Docker Compose installs (webui/gpu profiles);
- DevOpsBench v0 (≥ 500 items);
- CI with lint, types, tests and security scans.

**Out of scope:** execution, `--shell`, `analyze`, `inspect`/`incident`, prebuilt packs, Kubernetes deployment, single binary, multi-language, fine-tuning.

## 15. Future roadmap

| Horizon | Items |
|---|---|
| Next after MVP | `--shell` REPL with pasted-output troubleshooting loop; read-only MCP `search_docs` server; signed knowledge packs (permissive family first); version packs (K8s, PostgreSQL multi-version) |
| Mid | `analyze` for nginx.conf / Dockerfile / manifests / Terraform, backed by deterministic linters (hadolint, kube-linter, tflint) in context; more sources after licence review (GitLab, Ansible, Ubuntu, Debian, Azure/GCP docs); `doctor`-driven environment context |
| Later | sandboxed, approval-gated execution (new ADR + threat-model revision); `incident` assistant; single binary; Kubernetes Helm chart; DevOpsBench as a standalone published benchmark |

## 16. Hardware requirements

| Profile | Target | Default config | Est. total RAM | Open WebUI |
|---|---|---|---|---|
| Tiny | 2 CPU / 4 GB | Qwen3.5-2B Q4, small embed/rerank, 8k ctx | ~2.2–2.8 GB | off |
| Small | 4 CPU / 8 GB | Qwen3.5-4B Q4 | ~4–5 GB | optional |
| Medium | 8 CPU / 16 GB | Qwen3.5-9B Q4/Q5, 768-d embedder, base reranker, 16k | ~9–11 GB | on |
| GPU | NVIDIA 8–24 GB | see §8 | VRAM-bound | on |

Disk: about 1.5–7 GB for models, and on the order of 1 GB for indexes of the MVP corpus (estimate).

## 17. Performance expectations

| Metric | Target / expectation |
|---|---|
| Retrieval (warm, 100k chunks, Small) | p95 < 500 ms |
| `search` end-to-end (client mode) | < 1 s |
| Early abstain (no LLM call) | < 1 s |
| Generation, Tiny/Small CPU, ~400 tokens | ~15–60 s (estimate); streaming mandatory |
| Generation, GPU | a few seconds |
| App RSS excluding LLM | < 1 GB (estimated 250–700 MB) |
| Index capacity | 100k+ chunks without a database server |
| Full MVP ingest on Small | target < 1 h (embedding-bound; ADR-003 gate) |

## 18. Major risks

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R1 | **Small-model answer quality is too low** even with good context, especially on Tiny | Med–High | High | Early abstain, `search` as a fallback, deterministic warnings; benchmark many models; Tiny may be "search + short answers" |
| R2 | **CPU generation latency** makes the CLI feel slow | High | Med | Streaming, concise prompts, smaller max tokens, `search` instant path, GPU profile |
| R3 | **Duplicate of generic RAG tools** | Med | High | Invest in the five differentiators (§1); publish DevOpsBench early |
| R4 | **Licensing ambiguity** (nginx scope, embeddings-as-adaptation, MPL/LGPL packs) | Med | Med | Recipes-only distribution by default; legal review before packs |
| R5 | **Risk classifier false negatives** on obfuscated commands | Med | High | AST parsing, normalisation, "unknown = not safe", adversarial test set; still advisory-only |
| R6 | Parser breadth (Hugo shortcodes, SGML, roff, AsciiDoc) eats Phase 1 | High | Med | Start with 5 sources; normalised AST so each parser is isolated; accept lossy parsing where tests show answers are unaffected |
| R7 | Fast-moving model/runtime landscape makes defaults stale | High | Low | Catalog file, not code; contract tests; re-benchmark per release |
| R8 | Benchmark contamination or bias (our own items, judged by an LLM) | Med | Med | Command-match and deterministic checks first; LLM-judge only with rubric and human spot checks; held-out split |
| R9 | Ollama context truncation silently degrades answers | Med | Med | Dialect sets `num_ctx`; `doctor` warns; contract test |
| R10 | Open WebUI licence or behaviour changes | Med | Low | Optional profile, pinned tag, generic OpenAI façade |

## 19. Recommended technology stack

| Layer | Choice |
|---|---|
| Language | Python 3.11+ (`src/` layout, `uv` for env/lock) |
| CLI | Typer + Rich |
| API | FastAPI + uvicorn, Pydantic v2 schemas |
| Store / lexical | SQLite + FTS5 (stdlib `sqlite3`) |
| Vectors | numpy exact search (memory-mapped); usearch for scale-up |
| Embeddings / rerank | ONNX Runtime + `tokenizers` (fastembed or a thin wrapper) |
| LLM | llama.cpp `llama-server` / Ollama / any OpenAI-compatible endpoint, via `httpx` |
| Parsing | markdown-it-py, lxml (SGML/XML), docutils (RST, static only), roff/mandoc, tree-sitter-bash (risk) |
| Dedup | `datasketch` MinHash (or a small in-house implementation) |
| Logging / metrics | structlog JSON; optional prometheus-client |
| Quality | ruff, mypy, pytest, hypothesis, import-linter, bandit, pip-audit, gitleaks, Trivy |
| Packaging | PyPI wheel; Docker images (non-root, distroless/slim); Compose profiles |
| Licence | Apache-2.0 + DCO |

## 20. Implementation plan

| Phase | Deliverables | Exit gate |
|---|---|---|
| **1 Knowledge pipeline** | Repo scaffold (pyproject, CI, lint/type/test), core types, SQLite schema, registry + lock, git/local fetchers, Markdown + man parsers first, then SGML/XML/AsciiDoc, chunker, dedup, ONNX embedder, `ingest`/`update`/`sources` | 5 sources end to end; code blocks intact; zero re-embeds on unchanged update; ADR-003 gates |
| **2 Retrieval** | FTS5 tokenizer, dense search, RRF, reranker, query analyzer, filters, `search --explain`; DevOpsBench retrieval split (gold sources/chunks) | Hybrid beats BM25-only and dense-only on recall@10; p95 < 500 ms |
| **3 Local LLM** | Provider + 3 dialects + contract tests, prompts, JSON schema, validator (citations, grounding, risk classifier + rule pack + adversarial tests), confidence + abstain | ≥ 3 models/profile benchmarked; ADR-004 defaults confirmed |
| **4 API** | `/api/v1/*`, OpenAI façade with SSE and annotations, auth token, limits | Contract tests; OpenAPI spec |
| **5 CLI** | Full command set, renderers, `doctor`, `--json`, exit codes, client/embedded modes | Snapshot tests on Linux/macOS/WSL |
| **6 Open WebUI** | Compose stack with profiles, hardening, docs | Clean-machine install → cited answer in Open WebUI |
| **7 Evaluation** | DevOpsBench v0 (≥ 500 items), runner, report | Published report vs. MVP acceptance targets |
| **8 Optimisation** | Driven by Phase 7 measurements only | Measured improvements |

**Decisions confirmed by the project owner (2026-11-30):**

1. Apache-2.0 project licence: **approved**.
2. MVP source list, including the ⚠ items nginx, OpenTofu (MPL-2.0) and systemd (LGPL): **approved** for local ingestion. Redistribution in packs still requires legal review (ADR-009).
3. Single Python package replacing the `apps/` + `packages/` monorepo: **approved**.
4. Open WebUI off by default on the Tiny profile: **approved**.

---

## Document index

- Research: [competitive-analysis](docs/research/competitive-analysis.md) · [benchmarks](docs/research/benchmarks.md) · [data-sources](docs/research/data-sources.md) · [licensing](docs/research/licensing.md) · [models](docs/research/models.md) · [inference-runtimes](docs/research/inference-runtimes.md) · [embeddings](docs/research/embeddings.md) · [vector-databases](docs/research/vector-databases.md) · [rag-architecture](docs/research/rag-architecture.md) · [open-webui](docs/research/open-webui.md) · [security](docs/research/security.md)
- Architecture: [architecture](docs/architecture/architecture.md) · [mvp](docs/architecture/mvp.md) · [knowledge-model](docs/architecture/knowledge-model.md)
- Security: [threat-model](docs/security/threat-model.md) · [security-model](docs/security/security-model.md)
- Decisions: [ADR index](docs/adr/README.md)
