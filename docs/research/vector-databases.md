# Research: Vector stores, lexical (BM25) indexes, and the storage stack

Status: Phase 0 research. Retrieved and checked 2026-11-30.
Scale is 100k+ chunks to start, with a plausible growth path to ~1M. Hardware ranges from 2 CPU / 4 GB to 8 CPU / 16 GB, and the app should stay under ~1 GB RAM excluding the LLM. Retrieval must finish in under 500 ms on CPU.
Priorities, in order: small footprint, self-hosting, easy install (embedded, no extra server), retrieval quality, offline, low ops.

Labels: **[V]** verified this session against a cited source · **[S]** secondary source · **[U]** unverified / from memory · **[E]** engineering estimate to be benchmarked.

---

## 1. Key takeaways

1. **At 100k vectors, exact (brute-force) search is fast enough.** 100k × 384 float32 is 153.6 MB, and scoring a query is 38.4 M multiply-adds. A BLAS `matrix @ query` on one modern core runs on the order of **5–30 ms** [E]. At 768 dims or int8 the cost stays well under 100 ms. ANN only becomes necessary somewhere around **0.5–2M vectors**, or when RAM is tight. Exact search also gives perfect recall and makes metadata filtering trivial, because you mask before scoring.
2. **Hybrid search is essential for this corpus.** Flags (`--no-cache`, `-XX`), config keys (`proxy_pass`, `shared_buffers`), error strings and identifiers are lexical matches that dense models often miss. **SQLite FTS5** provides BM25 in the Python standard library's `sqlite3` with zero extra dependencies [U: FTS5 is compiled into CPython's bundled SQLite on python.org builds and most distros; verify on target platforms].
3. **SQLite is the best "single file, no server" substrate.** It stores documents, metadata, chunk text and the FTS5 index in one place, and can hold vectors as BLOBs. Vector search can be done in numpy (exact), via sqlite-vec (in-SQL), or via usearch (HNSW) when scaling up.
4. **Server databases (Qdrant server, Milvus, Postgres) break the "no extra server process" priority.** Keep them as optional deployment backends behind an interface, not the default.
5. **Avoid AGPL in the default stack.** ParadeDB `pg_search` is **AGPL-3.0** [V]. If a Postgres option is added, `pg_textsearch` (PostgreSQL licence) [V] or built-in `tsvector` are alternatives.

---

## 2. Comparison table

| Option | License | Mode | Hybrid / BM25 | Metadata filtering | Persistence | Index type | Python install weight [U] | OS / ARM | Maturity (late 2026) |
|---|---|---|---|---|---|---|---|---|---|
| **SQLite FTS5** | Public domain | Embedded (stdlib) | **BM25 built in** (`bm25()` with column weights); `unicode61`/`porter`/`trigram` tokenizers | Full SQL | Single file, WAL, ACID | Inverted index | **0 MB** (stdlib) | All, incl. ARM | Very mature |
| **sqlite-vec** | MIT/Apache-2.0 dual [U] | Embedded SQLite extension | Combine with FTS5 in SQL (RRF via CTEs — documented pattern [U]) | Metadata columns in `vec0` (v0.1.6+, Nov 2024) [V]; filters scan every row [V]; max ~16 metadata cols [S] | Inside the SQLite file | Brute force by default; **ANN (DiskANN, IVF, rescore) only in 0.1.10 alphas** [V] | ~1–2 MB wheel (`sqlite-vec`) | Linux/macOS/Windows, ARM [U]; needs `enable_load_extension` (not available in some Python builds, e.g. macOS system Python) [U] | **Pre-v1, breaking changes expected** [V]; single maintainer |
| **sqlite-vss** | MIT | SQLite extension (Faiss-based) | via FTS5 | limited | file | Faiss | heavy | no Windows [U] | **Not in active development; superseded by sqlite-vec** [V] — do not use |
| **numpy (exact)** | BSD | In-process | n/a (pair with FTS5) | Boolean mask before matmul | `.npy`/memmap or BLOBs in SQLite | Exact | ~15–20 MB (already a dependency) | All | Trivially mature |
| **usearch** | Apache-2.0 [U: LICENSE not confirmed in search] | In-process library | none | via predicate callback / external IDs [U] | Single file; can `view()` memory-mapped [U] | HNSW, int8/f16/binary quantization (int8 "almost no loss") [V] | ~2–5 MB wheel | Linux/macOS/Windows, ARM [U] | Production/Stable per PyPI classifier, v2.26.x [S] |
| **hnswlib** | Apache-2.0 | In-process library | none | filter callback [U] | save/load file (whole index in RAM) | HNSW | small, but often built from source [U] | Wheels vary [U] | Mature but slow-moving [U] |
| **FAISS (faiss-cpu)** | MIT | In-process library | none | ID selectors / bitsets [U] | write/read index files | Flat, IVF, HNSW, PQ, SQ | ~20–50 MB wheel [U] | Linux/macOS/Windows wheels via PyPI `faiss-cpu` (community) [U] | Very mature; reference ANN library |
| **LanceDB (OSS, embedded)** | Apache-2.0 [U] | Embedded (Rust core, Lance columnar files) | **Native FTS + hybrid**, `RRFReranker` default for hybrid in current docs [V]; built-in rerankers (CrossEncoder, ColBERT, Cohere…) [V] | SQL-like `where` pre/post filters [U] | Lance files on disk, versioned | IVF-PQ, IVF-HNSW-SQ; brute force without an index | **~100–200 MB** incl. `pyarrow` (+`pylance`) [U] | Linux/macOS/Windows, ARM [U] | Active; fast-moving API (docs disagree across versions [V]) |
| **Chroma (≥1.0)** | Apache-2.0 [V] | Embedded `PersistentClient` or server | BM25 **sparse embedding function** [V]; hybrid API focus is on Chroma Cloud [U] | `where` / `where_document` | SQLite + HNSW segments | HNSW | ~100+ MB (onnxruntime default EF, grpc, etc.) [U] | All [U] | Rust core since 1.0 ("4x faster") [V]; API churn history |
| **Qdrant local mode** (`QdrantClient(path=…)`) | Apache-2.0 | In-process Python (pure-Python impl.) | Sparse vectors supported [U] | Full Qdrant filter syntax | Local dir (SQLite-backed per client docs hint) [S] | **Likely exhaustive, no HNSW** [U]; documented for testing / small data [S] | ~20–40 MB (`qdrant-client`, grpc) [U] | All | Good for dev; **not intended for production scale** [S] |
| **Qdrant server** | Apache-2.0 | Server (Rust binary / Docker) | Dense + sparse (BM25/BM42) + server-side fusion (RRF/DBSF) [U] | Excellent, payload indexes | Durable, snapshots | HNSW, quantization, on-disk | client only | All incl. ARM | Mature; **extra process** |
| **Milvus Lite** | Apache-2.0 [V] | Embedded (`milvus-lite` pip) | BM25 full-text in Milvus 2.5+ [U]; in Lite? [U] | Yes | Local file | FLAT/IVF (subset of Milvus) [U] | heavy (~100+ MB) [U] | **Windows historically unsupported; 3.2.x claims Windows on Py3.10 in CI** [S] | Positioned for prototyping [U] |
| **DuckDB + `vss`** | MIT | Embedded | DuckDB `fts` extension (BM25) [U] | Full SQL | **HNSW persistence is experimental and gated by `hnsw_enable_experimental_persistence`**; WAL recovery incomplete, so corruption is possible on crash [V] | HNSW (usearch-based [U]) / exact `array_cosine_similarity` | ~30–50 MB wheel [U] | All | DuckDB is mature; **vss still experimental** [V] |
| **PostgreSQL + pgvector** | PostgreSQL licence | **Server** | `tsvector` (not true BM25); **ParadeDB `pg_search` BM25 = AGPL-3.0** [V]; **`pg_textsearch` v1.0 BM25 = PostgreSQL licence** [V] | Full SQL | Durable | HNSW, IVFFlat | psycopg only | All | Very mature; heavy ops for a single-user local tool |
| **Tantivy / tantivy-py** | MIT | Embedded library (Rust) | **BM25**, phrase queries, fast | Facets/fields | Directory of segments | Inverted index | ~5–10 MB wheel [U] | Linux/macOS/Windows wheels [U] | Tantivy mature; Python binding less so [U] |
| **bm25s** (newer pure-Python BM25) | MIT [U] | In-process | BM25 variants (scipy sparse) | No (do it yourself) | `.npz` save/load | Sparse matrix | numpy/scipy | All | Young, popular for RAG [U] |

---

## 3. Memory and latency estimates at target scale

### 3.1 Vectors (exact arithmetic + estimates)

| Config | Raw vectors | + HNSW graph (M=16, ~150–200 B/vec) [E] | Exact search latency, 1 query, 2 cores [E] |
|---|---|---|---|
| 100k × 384 fp32 | 153.6 MB | +15–20 MB | ~5–30 ms |
| 100k × 384 int8 | 38.4 MB | +15–20 MB | ~5–20 ms (int8 dot via numpy upcast is slower per element; usearch SIMD faster) |
| 100k × 768 fp32 | 307.2 MB | +15–20 MB | ~10–60 ms |
| 1M × 384 fp32 | 1.54 GB (too much for the 4 GB box) | +150–200 MB | ~100–300 ms exact; **use HNSW int8 (~0.55 GB) instead** |
| 1M × 384 int8 HNSW | 384 MB + ~170 MB | — | ~1–5 ms ANN |

Notes:
- Storing fp32 on disk and keeping **int8 or fp16 in RAM**, then rescoring the top-100 against fp32 read from SQLite or memmap, gives near-exact recall at roughly a quarter of the RAM [E]. This is the same idea as sqlite-vec's "rescore" index [V].
- `numpy.memmap` lets the OS page cache hold the matrix, which avoids double-counting RSS.

### 3.2 Lexical index (FTS5) [E]
- 100k chunks at ~300 tokens is ~30M tokens of text, ~120–200 MB. The FTS5 index typically adds **~30–100% of text size** on disk, depending on tokenizer and `detail=` option. Use `detail=column` or `full` (needed for phrase queries).
- Query latency for a BM25 top-50 over 100k docs is usually **single- to low-double-digit ms** [E]. Memory is only SQLite page cache, which is configurable (`PRAGMA cache_size`).
- **Tokenization matters for DevOps text.** `unicode61` splits on `-`, `_`, `.` and `/` by default, so `proxy_pass` becomes `proxy` + `pass`. Use `tokenchars` to keep `_` (and optionally `-`, `.`). Alternatively, index the text twice: once with a word tokenizer and once with `trigram` (substring and fuzzy matching of flags/paths; larger index) [U: verify trigram size overhead]. Also add a pre-tokenization step that emits both `proxy_pass` and `proxy pass`.

### 3.3 Total app RAM, default stack, 100k × 384 [E]
Python + deps ~80–150 MB, plus vectors 38–154 MB, plus embedder 50–200 MB, plus reranker 25–150 MB, plus SQLite cache 32–128 MB, which totals **≈ 250–700 MB**. That is inside the 1 GB budget.

---

## 4. Evaluation against priorities

| Criterion | SQLite+FTS5+numpy | SQLite+FTS5+sqlite-vec | LanceDB | Chroma | Qdrant local | Qdrant server | DuckDB vss | Postgres+pgvector |
|---|---|---|---|---|---|---|---|---|
| Footprint | ★★★ | ★★★ | ★★ (pyarrow) | ★★ | ★★ | ★★ | ★★ | ★ |
| No extra server | ✔ | ✔ | ✔ | ✔ (embedded) | ✔ | ✘ | ✔ | ✘ |
| Install ease (pip, all OS) | ★★★ (stdlib + numpy) | ★★ (extension loading quirks) | ★★ | ★★ | ★★★ | ★★ (Docker/binary) | ★★ | ★ |
| Hybrid BM25 | ✔ FTS5 | ✔ FTS5 | ✔ native | ~ (sparse EF) | ~ (sparse) | ✔ | ✔ (fts ext) | ✔ (licence caveat) |
| Filtering | SQL + mask | SQL (scan) | ✔ | ✔ | ✔ | ✔✔ | SQL | SQL |
| Scale to 1M+ | add usearch | ANN in alpha | ✔ | ✔ | ✘ | ✔✔ | experimental | ✔✔ |
| Stability risk | lowest | pre-v1 | API churn | API churn | n/a | low | experimental persistence | low |
| Single-file backup / prebuilt index distribution | ✔ one `.db` (+ `.npy`) | ✔ one `.db` | directory | directory | directory | snapshot | one file | dump |

---

## 5. Recommendation

### 5.1 Default stack (Phase 1): "one SQLite file + in-process vectors"

```
index.db (SQLite, WAL)
 ├── documents(id, source, product, version, path, title, license, sha256, fetched_at)
 ├── chunks(id, doc_id, parent_id, ord, heading_path, kind[text|code|table|synopsis],
 │          lang, text, context_header, token_count, sha256, simhash)
 ├── chunks_fts  USING fts5(heading_path, context_header, text,
 │               content='chunks', tokenize="unicode61 tokenchars '_-.'")   -- BM25
 ├── embeddings(chunk_id, model_id, dims, vec BLOB)                         -- fp32 source of truth
 └── meta(key, value)    -- embed model id, prefixes, dims, schema version, corpus snapshot
vectors.i8.npy / in-RAM matrix built at startup from `embeddings` (int8 or fp32)
```

- **Lexical:** FTS5 `bm25(chunks_fts, w_heading, w_ctx, w_text)` top-50.
- **Dense:** exact cosine over an in-RAM numpy matrix (fp32 if it fits, int8 + fp32 rescore otherwise), top-50, with a pre-filter mask by product/version.
- **Fuse:** RRF (see rag-architecture.md §5), then rerank the top-20–50.
- **Why:** there are zero server processes, and the only binary dependency is numpy, which the embedder already needs. There is one file to back up or ship as a prebuilt index. Recall is exact, ACID updates are free, it works identically on Windows/macOS/Linux/ARM, and 100k-scale latency is about 10–50 ms for both legs [E].
- **Memory:** ≈ 40–160 MB vectors + FTS page cache. App total ≈ 250–700 MB [E].

### 5.2 Optional accelerator: sqlite-vec
Use it when you want vector search *inside* SQL (one query joining filters, FTS and KNN) or want to avoid loading the matrix at startup. Keep it optional because it is pre-v1 and its ANN indexes are only in alphas [V]. Some Python builds disable extension loading [U].

### 5.3 Scale-up path (500k–5M chunks, or 16 GB boxes hosting many corpora)
1. **usearch HNSW (int8) memory-mapped next to `index.db`.** Keep SQLite for text, metadata and FTS5. The index is a file rebuilt from `embeddings`, so there is no migration. ~0.55 GB at 1M×384 [E].
2. **LanceDB** if columnar storage, versioning and native hybrid are wanted in one embedded engine. Its cost is ~100–200 MB of pyarrow dependencies and API churn.
3. **Qdrant server** for multi-user / team deployments (Docker Compose profile). It is the only option here that adds a process, and it brings mature filtering, quantization and server-side hybrid fusion.

Put all of these behind a `VectorIndex` protocol (`add(ids, vecs)`, `search(q, k, allow_ids=None)`, `remove(ids)`, `save()/load()`) and a `LexicalIndex` protocol. That way the backend is a config switch, and the RAG pipeline never imports a vendor SDK.

### 5.4 Rejected for default
- **sqlite-vss:** abandoned [V].
- **Chroma:** heavier, history of API churn, and BM25/hybrid oriented to Cloud [U]. Not better than SQLite+FTS5 at this scale.
- **Qdrant local mode:** documented for testing / small data [S]. Server mode adds a process.
- **Milvus Lite:** heavy, and Windows support only recently claimed [S].
- **DuckDB vss:** HNSW persistence experimental, with crash-corruption risk [V].
- **Postgres + pgvector (+ pg_search):** a server, ops burden, and AGPL for ParadeDB [V]. Fine for an optional enterprise backend later.

---

## Sources (all retrieved 2026-11-30)
- sqlite-vec repo/README (successor to sqlite-vss, pre-v1 warning): https://github.com/asg017/sqlite-vec ; releases (0.1.10 alphas: rescore/IVF/DiskANN): https://github.com/asg017/sqlite-vec/releases ; v0.1.6 metadata columns: https://newreleases.io/project/github/asg017/sqlite-vec/release/v0.1.6 ; https://alexgarcia.xyz/blog/2024/sqlite-vec-metadata-release/index.html
- sqlite-vss (not in active development): https://github.com/asg017/sqlite-vss/
- SQLite FTS5 documentation: https://www.sqlite.org/fts5.html
- LanceDB hybrid search & reranking: https://docs.lancedb.com/search/hybrid-search ; https://docs.lancedb.com/reranking ; https://docs.lancedb.com/search/index.md
- Chroma 1.0 (Rust core): https://www.trychroma.com/project/1.0.0 ; BM25 sparse EF: https://docs.trychroma.com/integrations/embedding-models/chroma-bm25 ; licence: https://trychroma.com/products/chromadb
- Qdrant client local mode: https://github.com/qdrant/qdrant-client ; https://docs.langchain.com/oss/python/integrations/vectorstores/qdrant.md
- Milvus Lite: https://pypi.org/project/milvus-lite/ ; https://simple-repository.app.cern.ch/project/milvus-lite
- DuckDB vss: https://duckdb.org/docs/current/core_extensions/vss
- ParadeDB AGPL: https://paradedb.com/blog/agpl ; pg_search: https://pgxn.org/dist/pg_search/0.24.3/ ; pg_textsearch v1.0: https://www.postgresql.org/about/news/pg_textsearch-v10-3264
- usearch: https://pypi.org/project/usearch/ ; https://github.com/unum-cloud/usearch
- FAISS: https://github.com/facebookresearch/faiss ; hnswlib: https://github.com/nmslib/hnswlib ; tantivy-py: https://github.com/quickwit-oss/tantivy-py ; bm25s: https://github.com/xhluca/bm25s (not re-verified this session)
