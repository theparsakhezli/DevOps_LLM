# ADR-010: Project code licence: Apache-2.0

- Status: Accepted (Phase 0)
- Date: 2026-11-30
- Research: [../research/licensing.md](../research/licensing.md) §d

## Decision

DevOps LLM's own code, prompts, rule packs and DevOpsBench items authored by the project are licensed **Apache-2.0**, with DCO sign-off (`Signed-off-by`) on contributions.

## Why not MIT

Both are permissive and compatible with our dependencies. Apache-2.0 adds an **explicit patent grant and patent-retaliation clause**, which matters for ML/infra tooling that companies will embed. It has a **NOTICE mechanism** that fits our attribution-heavy model. It defines what a contribution is. It is the norm across CNCF and ML-infra projects (Kubernetes, Prometheus, llama.cpp ecosystem tools, Qwen weights). MIT stays an acceptable fallback, but there is no reason to choose it here.

## Scope notes

- Third-party documentation is **not** covered by our licence. Each source keeps its own licence ([ADR-009](ADR-009-knowledge-distribution.md)).
- Model weights keep their own licences. Defaults are Apache-2.0/MIT only ([ADR-004](ADR-004-llm-runtime.md)).
- Open WebUI is pulled as an unmodified upstream image under its own non-OSI licence ([ADR-006](ADR-006-open-webui-integration.md)).
- DevOpsBench may later move to a separate repo. Its items will be Apache-2.0 or CC-BY-4.0, decided at publication.
