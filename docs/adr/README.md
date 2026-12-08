# Architecture Decision Records

| ADR | Title | Status |
|---|---|---|
| [001](ADR-001-local-first.md) | Local-first, offline-capable by default | Accepted |
| [002](ADR-002-vector-database.md) | SQLite (docs + FTS5) + in-memory exact vector search | Accepted, revisit after Phase 2 |
| [003](ADR-003-embedding-model.md) | Embedding/reranking models on ONNX Runtime, no PyTorch at runtime | Proposed, Phase 1 gates |
| [004](ADR-004-llm-runtime.md) | LLM runtime and provider abstraction | Accepted (defaults Proposed) |
| [005](ADR-005-hybrid-retrieval.md) | Hybrid retrieval: BM25 + dense + RRF + rerank; no RAG framework | Accepted |
| [006](ADR-006-open-webui-integration.md) | Open WebUI via an OpenAI-compatible façade | Accepted |
| [007](ADR-007-cli.md) | CLI first-class; Python + Typer + Rich | Accepted |
| [008](ADR-008-advisory-only-mvp.md) | Advisory-only MVP; no command execution | Accepted |
| [009](ADR-009-knowledge-distribution.md) | Recipes by default; licence-segregated packs optional | Accepted (packs need legal review) |
| [010](ADR-010-project-license.md) | Project code licence: Apache-2.0 | Accepted |

Format: context → decision → alternatives/rejected → consequences. Superseding an ADR means adding a new one and marking the old one `Superseded by ADR-NNN`. Accepted ADRs are never edited in place.
