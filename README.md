# DevOps LLM

> Local AI for DevOps: cited, risk-labelled command answers from a small model running on your own hardware.

**Status: Phase 3 (local LLM answers) core working.** `devopsllm ask` answers from official docs with a 3B model on your CPU, cites its sources, verifies commands against the docs, labels their risk, and never sends anything off your machine. Reports: [Phase 0](PHASE_0_REPORT.md) · [Phase 1](PHASE_1_REPORT.md) · [Phase 2](PHASE_2_REPORT.md) · [Phase 3 progress](PHASE_3_REPORT.md) · [Privacy](docs/privacy.md).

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

devopsllm search "pod stuck in CrashLoopBackOff"            # hybrid search, ~70 ms, no LLM
devopsllm search "allow remote connections" --software postgresql --explain
devopsllm eval-retrieval         # DevOpsBench retrieval: hit@k / MRR / latency per config
```

See [docs/knowledge-base.md](docs/knowledge-base.md). On the 85-question retrieval benchmark, the right document is in the top 5 for 95% of questions ([report](evaluation/reports/retrieval-v0-tuned.md)).

Answers with a local model (setup in [docs/models.md](docs/models.md)):

```bash
devopsllm model-pull granite-4.1-3b                 # once, 2.1 GB, sha256-verified
devopsllm ask "docker container keeps restarting, how do I debug it"
devopsllm eval-answers                              # benchmark local models offline
```

Browser chat with Open WebUI ([docs/open-webui.md](docs/open-webui.md)):

```bash
devopsllm serve                                   # local API on 127.0.0.1:8484, model kept loaded
cd deploy/openwebui && docker compose up -d       # then open http://127.0.0.1:3000
```

**Not built yet:** a Docker image for DevOps LLM itself, risk labels for commands that appear only in answer prose, and command execution (deliberately out of scope).

## Documentation

- Architecture: [docs/architecture/architecture.md](docs/architecture/architecture.md) · MVP: [docs/architecture/mvp.md](docs/architecture/mvp.md) · Knowledge model: [docs/architecture/knowledge-model.md](docs/architecture/knowledge-model.md)
- Decisions: [docs/adr/](docs/adr/README.md) · Security: [docs/security/](docs/security/threat-model.md) · Research: [docs/research/](docs/research/)
- Development: [docs/development.md](docs/development.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md)

## Licence

Apache-2.0 ([ADR-010](docs/adr/ADR-010-project-license.md)). Third-party documentation keeps its own licence and is **not** redistributed by this repository: you fetch and index it locally ([ADR-009](docs/adr/ADR-009-knowledge-distribution.md)). Open WebUI, an optional interface, is distributed under its own non-OSI licence.
