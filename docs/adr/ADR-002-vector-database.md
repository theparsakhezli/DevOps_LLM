# ADR-002: Storage and index: SQLite (docs + FTS5) + in-memory exact vector search

- Status: Accepted (Phase 0). Revisit after Phase 2 retrieval benchmarks.
- Date: 2026-11-30
- Research: [../research/vector-databases.md](../research/vector-databases.md)

## Context

Priorities, in order: small footprint, self-hosting, easy install, retrieval quality, offline, low ops complexity. Target: 100k+ chunks, retrieval < 500 ms on 2 vCPU, app RAM < 1 GB excluding the LLM, runs on Linux/macOS/Windows/ARM. We need BM25 as well as vectors ([ADR-005](ADR-005-hybrid-retrieval.md)), plus metadata filtering (software, version, category, licence).

## Decision

- **One SQLite database file** (`knowledge.db`) holds sources, documents, sections, chunks, metadata and the lock state.
- **SQLite FTS5** provides BM25 lexical search. We configure a code-friendly tokenizer so tokens like `proxy_pass`, `--force`, `kube-proxy` and `ExecStart` survive. That means a custom `tokenchars` setting on `unicode61`, plus a parallel column with an identifier-split variant. Column weights favour title and heading path.
- **Vectors** are stored as a contiguous float32/int8 matrix file (`vectors.npy`, memory-mapped) with a row → chunk_id map. Search is **exact (brute-force) cosine via numpy**: about 40–160 MB at 100k × 384 and roughly 5–30 ms per query (estimated; to be benchmarked). Metadata filters run as SQL pre-filters producing a row mask.
- Everything sits behind a `VectorIndex` / `LexicalIndex` interface so backends can be swapped.

## Scale-up path (not MVP)

| Trigger | Option |
|---|---|
| > ~500k chunks or latency over budget | `usearch` HNSW (int8) behind the same interface |
| Prefer one embedded columnar store | LanceDB (embedded, Apache-2.0) |
| Multi-user / team server | Qdrant server or PostgreSQL + pgvector |

## Rejected

- **Chroma, Qdrant server, Milvus:** heavier processes or dependencies with no quality benefit at our scale.
- **sqlite-vec:** promising, but pre-1.0 with ANN still alpha. Kept as an optional backend.
- **sqlite-vss:** no longer maintained.
- **DuckDB VSS:** persistence still experimental.
- **ParadeDB `pg_search`:** AGPL, and requires a server.
- **FAISS:** fine, but adds a native dependency we don't need at 100k scale.

## Consequences

- Zero extra services. The knowledge base is two files that are easy to back up, ship as a pack and checksum.
- No ANN index tuning, and recall is exact.
- Concurrent writes are limited (a single writer during ingest), which is acceptable.
