# DevOps LLM

> Local AI for DevOps: cited, risk-labelled command answers from a small model running on your own hardware.

**Status: Phase 1 (knowledge pipeline) complete. No question answering yet.** Reports: [Phase 0 research and architecture](PHASE_0_REPORT.md) · [Phase 1 knowledge pipeline](PHASE_1_REPORT.md).

DevOps LLM will be a self-hostable, offline-capable assistant for Linux, containers, Kubernetes, networking, IaC, databases and security. It answers from a curated, licence-tracked documentation corpus. Each command it suggests is checked against the cited docs and labelled by a deterministic risk classifier. It never executes commands.

## What works today

The local knowledge base, built from official documentation:

```bash
pip install -e .                 # Python ≥ 3.11; no PyTorch needed
devopsllm sources                # 13 sources: Docker, Kubernetes, PostgreSQL, systemd, nginx,
                                 # OpenTofu, Prometheus, Helm, Traefik, OpenSSH, OWASP,
                                 # tldr-pages, local man pages
devopsllm ingest                 # fetch (pinned git commits) → parse → chunk → dedup → embed → index
devopsllm update                 # incremental: only changed docs re-processed, only changed text re-embedded
devopsllm knowledge              # stats
```

See [docs/knowledge-base.md](docs/knowledge-base.md).

**Not built yet:** retrieval, answers, `ask`/`search`, the API and Open WebUI integration (Phases 2–6).

## Documentation

- Architecture: [docs/architecture/architecture.md](docs/architecture/architecture.md) · MVP: [docs/architecture/mvp.md](docs/architecture/mvp.md) · Knowledge model: [docs/architecture/knowledge-model.md](docs/architecture/knowledge-model.md)
- Decisions: [docs/adr/](docs/adr/README.md) · Security: [docs/security/](docs/security/threat-model.md) · Research: [docs/research/](docs/research/)
- Development: [docs/development.md](docs/development.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md)

## Licence

Apache-2.0 ([ADR-010](docs/adr/ADR-010-project-license.md)). Third-party documentation keeps its own licence and is **not** redistributed by this repository: you fetch and index it locally ([ADR-009](docs/adr/ADR-009-knowledge-distribution.md)). Open WebUI, an optional interface, is distributed under its own non-OSI licence.
