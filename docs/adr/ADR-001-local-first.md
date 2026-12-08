# ADR-001: Local-first, offline-capable by default

- Status: Accepted (Phase 0)
- Date: 2026-11-30

## Context

DevOps LLM's target users are DevOps engineers, sysadmins and homelab operators. Their queries often contain internal hostnames, IPs, pasted logs and sometimes secrets. Many work in air-gapped or restricted networks. The project's stated goal is "maximum DevOps usefulness per GB of RAM" on hardware down to a 2 CPU / 4 GB VPS.

## Decision

1. All runtime components needed to answer a question run locally: the LLM (via a local runtime), the embedding model, the reranker, the index, the document store, the CLI and the API.
2. After installation and an initial knowledge build or download, the system works with **no network access**. `devopsllm offline` / `DEVOPSLLM_OFFLINE=1` enforces this: any outbound connection attempt by our process is an error.
3. Network access is needed only for: installing packages and images, downloading model weights, fetching or updating knowledge sources, and **optional** remote LLM providers.
4. Remote providers (any OpenAI-compatible endpoint, including cloud ones) are opt-in plugins. When one is active, the CLI and API mark answers with "query sent to <host>".
5. **No telemetry.** If telemetry is ever added, it will be opt-in, documented, and off by default.

## Consequences

- The default model must be small, so answer quality depends on retrieval quality. That is the project's core bet ([ADR-005](ADR-005-hybrid-retrieval.md)).
- Embeddings must be computed locally on CPU, which constrains model choice ([ADR-003](ADR-003-embedding-model.md)).
- The storage stack must be embedded, with no mandatory database server ([ADR-002](ADR-002-vector-database.md)).
- We give up the convenience of hosted search and hosted models as defaults.
