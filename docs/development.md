# Development

## Layout

```text
src/devopsllm/
├── core/          types (Block, Chunk, LicenseInfo…) and config (paths, offline flag)
├── ingestion/
│   ├── registry.py   TOML recipe loader + validation (https-only git, SPDX licence required)
│   ├── fetchers.py   git (blobless, shallow, sparse, pinned) and local fetchers
│   ├── parsers/      markdown.py (plain/hugo/docusaurus/mkdocs/tldr), man.py (man(7) + mdoc(7)),
│   │                 docbook.py (PostgreSQL SGML, systemd XML), nginx_xml.py (nginx.org)
│   ├── chunker.py    structure-aware chunking, command extraction, chunk typing
│   ├── dedup.py      exact + MinHash/LSH near-duplicate detection
│   └── pipeline.py   orchestration, lockfile, incremental logic, reports
├── store/         db.py (SQLite schema, FTS5 ×2, embedding cache), vectors.py (.npy matrix)
├── embeddings/    catalog.py (pinned models), onnx.py (ONNX Runtime embedder)
└── cli/           Typer app
knowledge/sources/ source recipes (no third-party content)
tests/             unit/, integration/ (offline: fake embedder + local git repos), fixtures/
```

Phase 1 implements ingestion only. Retrieval, generation, the API, the full CLI and evaluation are Phases 2–7 ([PHASE_0_REPORT.md](../PHASE_0_REPORT.md) §20).

## Commands

```bash
make install     # pip install -e ".[dev]"
make check       # ruff check + format check, mypy --strict, offline tests
make test-all    # includes tests marked network/slow
```

CI (`.github/workflows/ci.yml`) runs:

- lint and types;
- tests on Linux, macOS and Windows × Python 3.11–3.13;
- `pip-audit`, `bandit`, gitleaks;
- a wheel build.

## Invariants worth knowing

- **Code blocks are atomic** up to `atomic_max_tokens`. A seeded property test (`test_code_blocks_are_never_split`) enforces this, plus exact reconstruction for larger blocks.
- **Bump `PARSER_VERSION`** when parser or chunker output changes. The embedding cache makes this cheap: only text that actually changed is re-embedded.
- **The embedding model identity** (`model@revision`) is stored in the DB. Switching models requires a rebuild; the pipeline refuses to mix vectors from two models.
- **Windows:** vector files are written per generation behind an atomically replaced `vectors.json` pointer, because a memory-mapped file cannot be replaced while a reader holds it.
