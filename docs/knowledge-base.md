# Knowledge base

DevOps LLM answers from a **local knowledge base**: an index you build on your machine from official, licence-checked documentation. This repository ships *recipes* for fetching that documentation, never the documentation itself ([ADR-009](adr/ADR-009-knowledge-distribution.md)).

## Quick start

```bash
devopsllm sources                       # what can be ingested, licences, current state
devopsllm ingest                        # all sources (first run downloads docs + the embedding model)
devopsllm ingest -s tldr-pages -s openssh-man   # just some sources
devopsllm knowledge                     # statistics
devopsllm update                        # move to the latest upstream revisions
```

Everything is stored under `DEVOPSLLM_HOME`:

| OS | Default location |
|---|---|
| Linux/macOS | `~/.local/share/devopsllm` (or `$XDG_DATA_HOME/devopsllm`) |
| Windows | `%LOCALAPPDATA%\devopsllm` |

| Path | Contents |
|---|---|
| `knowledge/knowledge.db` | SQLite: sources, documents, chunks, FTS5 indexes, embedding cache |
| `knowledge/vectors-*.npy`, `vectors.json` | dense vector matrix used for semantic search |
| `knowledge/knowledge.lock` | the exact upstream commit of every ingested source |
| `sources/<id>/` | sparse, blobless git checkouts of the sources |
| `models/` | embedding model files (pinned revision + SHA-256) |

## Sources (Phase 1)

| id | Content | Licence | Notes |
|---|---|---|---|
| `tldr-pages` | example-first command reference (common, linux, osx) | CC-BY-4.0 | |
| `docker-docs` | Docker Engine, Compose, Build, get-started | Apache-2.0 | |
| `kubernetes-docs` | kubernetes.io English docs; examples inlined | CC-BY-4.0 | version is read from the docs' `hugo.toml` |
| `prometheus-docs` | Prometheus server docs (config, PromQL, storage) | Apache-2.0 | |
| `helm-docs` | helm.sh docs | MIT | |
| `traefik-docs` | Traefik Proxy docs | MIT | |
| `openssh-man` | OpenSSH manual pages (ssh, sshd_config, …) | BSD-style | |
| `postgresql-docs` | PostgreSQL 19 documentation (DocBook) | PostgreSQL | page URLs come from element ids |
| `systemd-man` | systemd manual pages (DocBook XML) | LGPL-2.1-or-later | libsystemd C-API pages excluded; pack redistribution needs legal review |
| `nginx-docs` | nginx.org modules, directives, how-tos (nginx XML) | unconfirmed for docs text | **not redistributable** until legal review; local ingestion approved |
| `opentofu-docs` | OpenTofu docs (Docusaurus MDX; code examples inlined) | MPL-2.0 | used instead of BUSL-licensed Terraform docs; pack use needs legal review |
| `owasp-cheatsheets` | OWASP Cheat Sheet Series | CC-BY-SA-4.0 | share-alike: segregated pack family |
| `local-man` | man pages installed on **this** machine (`/usr/share/man`) | per package | local-only, never redistributed; skipped where absent (e.g. Windows) |

Still planned and not implemented (they need parsers that don't exist yet):

| Source | Needs |
|---|---|
| GitHub Actions docs | Liquid templating and YAML-backed reusable snippets |
| Git documentation | an AsciiDoc parser |
| NIST SP 800-123/190 | PDF text extraction |

See [architecture/mvp.md](architecture/mvp.md).

## How updates work

- `ingest` is **reproducible**. It uses the commit pinned in `knowledge.lock`, and only fetches the branch tip for sources that have no pin yet.
- `update` fetches the latest commit, moves the pin, and processes **only what changed**:
  - Unchanged files are skipped. Each file's content hash includes the parser version and recipe options.
  - Changed files are re-chunked. Vectors are reused from the embedding cache whenever a chunk's text is unchanged.
  - Files deleted upstream are removed from both search indexes.
- The report lists added, changed, unchanged and removed documents per source, plus the number of chunks actually embedded.

## Offline use

After the first `ingest`, everything is local. Set `DEVOPSLLM_OFFLINE=1` to forbid network access. Ingest then works from existing checkouts and cached models, and `update` refuses to run.

## Build time

Embedding is the slow step: about 6–9 chunks/s on 2 vCPU and 15–18 chunks/s on 12 cores for typical ~200-token chunks (measured; see [ADR-003](adr/ADR-003-embedding-model.md)). The current sources produce roughly 22k chunks. That is a one-time cost of tens of minutes on a workstation and a few hours on a 2-vCPU VPS. Later updates embed only changed text.

## Adding a source

Write a recipe in `knowledge/sources/<id>.toml`. Copy an existing one; `kubernetes-docs.toml` shows every option. Required fields are `id`, `name`, `software`, `category`, `parser` (`markdown` | `man` | `docbook` | `nginx-xml`), `include`, `[fetch]` (https git or local paths) and `[license]` (SPDX id, attribution, redistributable). Markdown flavors are `plain`, `hugo`, `docusaurus`, `mkdocs` and `tldr`. URL templates may use `{path}`, `{name}`, `{file}`, `{rel}` and document metadata such as `{id}` or `{link}`. A missing value yields no URL, never a guessed one. See [CONTRIBUTING.md](../CONTRIBUTING.md) for the licence rules.
