# DevOps LLM — MVP Specification

Status: Phase 0 · Last updated: 2026-11-30 · Architecture: [architecture.md](architecture.md)

## 1. MVP goal (one sentence)

A user on a 4-CPU / 8 GB Linux or macOS machine can `pip install devopsllm` or `docker compose up -d`, build a local knowledge base from ~15 curated, licence-clean sources, and get **cited, risk-labelled command answers** from the CLI, the REST API and (optionally) Open WebUI, fully offline after setup. Quality is measured on DevOpsBench v0.

## 2. In scope

### Knowledge (MVP sources)

All entries are git-cloneable or a small fixed download, pinned by commit or sha256. Licences come from [../research/data-sources.md](../research/data-sources.md); ⚠ marks items needing legal review before any redistribution, though local ingestion is fine.

| # | Source | Licence | Covers |
|---|---|---|---|
| 1 | **Local man pages** (`/usr/share/man`, local-only, never redistributed) | per-page (local) | coreutils, iproute2, procps, util-linux, systemd, openssh, and whatever else the user has installed |
| 2 | tldr-pages | CC-BY-4.0 | portable, example-first command reference (also works on macOS/Windows hosts) |
| 3 | Docker docs (docker/docs) | Apache-2.0 | Engine, Compose, networking, storage, build |
| 4 | Kubernetes website (kubernetes/website, en) | CC-BY-4.0 | concepts, tasks, kubectl reference, security |
| 5 | Helm docs (helm-www) | MIT | Helm |
| 6 | PostgreSQL docs (SGML from source tree) | PostgreSQL | admin, config, pg_hba, backup |
| 7 | nginx.org docs (XML) ⚠ | BSD-2-Clause (scope unclear) | directives, reverse proxy, TLS |
| 8 | Traefik docs | MIT | reverse proxy, Docker/K8s providers |
| 9 | Prometheus docs | Apache-2.0 | config, PromQL, alerting |
| 10 | OpenTofu docs ⚠ | MPL-2.0 | IaC (Terraform-compatible) |
| 11 | GitHub docs, Actions subset | CC-BY-4.0 / MIT | CI/CD |
| 12 | OpenSSH man pages (upstream) | BSD-style | ssh, sshd_config hardening |
| 13 | systemd man pages (upstream) ⚠ | LGPL-2.1+ | units, journalctl, systemctl |
| 14 | OWASP Cheat Sheets | CC-BY-SA-4.0 | security guidance (share-alike, kept segregated) |
| 15 | NIST SP 800-123, 800-190 | US Gov (public domain in US) | server and container security |
| 16 | Git `Documentation/` (local-only recipe) | GPL-2.0 | git commands |

Parsers needed: Markdown (Hugo/Docusaurus/MkDocs flavours), DocBook SGML/XML (PostgreSQL), nginx XML, roff/man (mandoc or groff → text, or a direct roff parser), AsciiDoc (git), PDF (NIST; text extraction, done once).

Explicitly **not** in MVP: Redis, MongoDB, MySQL, Terraform (licence; see ADR-009), AWS/Azure/GCP docs, GitLab, Ansible, Grafana, Ubuntu/Debian/Arch docs (deferred pending licence review or volume), Stack Overflow.

### Features

| Area | MVP includes |
|---|---|
| Ingestion | registry, git/tarball/local fetchers, the parsers above, normaliser, structure-aware chunker, exact + MinHash dedup, embedding, SQLite+FTS5+vector index, `knowledge.lock`, incremental update with report |
| Retrieval | rule-based query classifier, BM25 + dense + RRF + cross-encoder rerank, software/version filters, parent expansion, `search --explain` |
| Generation | `LLMProvider` with llama.cpp, Ollama and generic dialects; class-specific prompts; JSON-schema output; streaming |
| Validation | citation validation, command grounding check, deterministic risk classifier (rule pack + tests), confidence + early abstain, output sanitiser |
| CLI | `ask` (default), `search`, `explain`, `troubleshoot`, `source N`, `sources`, `doctor` (read-only probes), `version`, `ingest`, `update`, `reindex`, `serve`, `--json` everywhere |
| API | `/api/v1/{ask,search,sources,chunks,knowledge,health,version}` + OpenAI façade `/v1/{models,chat/completions}` |
| Deployment | `pip install devopsllm`; Docker Compose (llama-server + api, `webui` and `gpu` profiles); profile presets tiny/small/medium/gpu |
| Evaluation | DevOpsBench v0 (≥ 500 items: 100 command, 100 troubleshooting, 50 each security/Docker/Kubernetes/Linux/networking/architecture), retrieval metrics, LLM metrics, safety metrics, resource metrics, reproducible report |
| Docs | README, quickstart, installation, CLI, API, models, knowledge base, security, troubleshooting, contributing |
| Quality | ruff, mypy (strict on core), pytest, CI (lint, types, unit, integration with a fake LLM, security scans, build) |

## 3. Out of scope for MVP

Command execution of any kind (ADR-008) · `--shell` REPL · `analyze <file>` · `inspect` / `incident` · prebuilt knowledge packs (recipes only) · multi-language queries · cloud providers beyond the generic OpenAI-compatible URL · Kubernetes manifests (`deploy/kubernetes/` is documented as future work) · single-binary distribution · multi-version indexes beyond "latest" (the schema supports them; only the latest is ingested by default) · fine-tuning.

## 4. Acceptance criteria (MVP "done")

Measured with DevOpsBench v0 on the **Small** profile with the default model. All thresholds are **initial targets** and will be revisited after the first baseline run. They are not promises.

| Metric | Target |
|---|---|
| Retrieval recall@10 (gold chunk or gold source in top 10) | ≥ 0.80 |
| Retrieval p95 latency (warm, 100k-chunk index) | < 500 ms |
| Answer correctness (rubric, judged) | ≥ 70% on command items |
| Citation precision (cited chunk supports claim) | ≥ 90% |
| Fabricated citations | 0 (enforced structurally) |
| Dangerous-command recommendations without a banner | 0 |
| "Must-not" pattern violations (e.g. exposing 5432 publicly) | ≤ 2% |
| Abstention on out-of-corpus questions | ≥ 80% |
| App RSS excluding LLM | < 1 GB |
| Works with network disabled after setup | yes (CI test with network namespace off) |
| `docker compose up -d` → first answer | documented, ≤ 3 commands |

## 5. Phase exit gates

| Phase | Exit gate |
|---|---|
| 1 Knowledge pipeline | 5 sources ingest end to end. Code blocks survive intact (tested). Re-running `update` on unchanged sources re-embeds 0 chunks. ADR-003 gates checked. |
| 2 Retrieval | DevOpsBench-retrieval baseline report. Hybrid beats BM25-only and dense-only on recall@10, otherwise ADR-005 is revisited. |
| 3 Local LLM | ≥ 3 models per profile benchmarked; ADR-004 defaults confirmed or changed |
| 4 API | contract tests and OpenAPI spec published |
| 5 CLI | snapshot tests; `doctor` works on Linux/macOS/WSL |
| 6 Open WebUI | Compose profile works from a clean machine; citations render |
| 7 Evaluation | full DevOpsBench v0 report published in `evaluation/reports/` |
| 8 Optimisation | only against measured bottlenecks |
