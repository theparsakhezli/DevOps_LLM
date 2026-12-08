# DevOps LLM — Phase 1 Report: Knowledge Pipeline

Date: 2026-12-01 · Status: **Phase 1 exit gate met**, with ADR-003 gate 2 (build speed on small hardware) failed and recorded. Phase 2 (retrieval) not started.

All numbers below were measured on this project's machine: a 12-core x86-64 Windows workstation running Python 3.14 and onnxruntime 1.32. None are projections unless marked *estimate*.

## 1. Summary

The ingestion pipeline is built and tested end to end. It runs registry → fetch → parse → clean → chunk → dedup → embed → index. It builds a local, offline knowledge base of **12 official documentation sources**, holding about 36k chunks (exact count in §3), with **0 parse errors**. Updates are incremental and verified at full scale. Two problems found along the way change the plan:

1. **Embedding is the bottleneck.** It runs at ~4–6 chunks/s on 12 threads with real documentation chunks. A first build on a 2-vCPU host would take several hours (*estimate*). Retrieval and updates are unaffected.
2. **"Never split code blocks" needed one exception.** Some reference tables and sample config files run to 12k tokens. They are now split only above 1,200 tokens, at row or top-level-key boundaries, and the split is covered by a property test.

## 2. Exit gate (from [mvp.md](docs/architecture/mvp.md) §5)

| Gate | Result | Evidence |
|---|---|---|
| ≥ 5 sources ingest end to end | **12 sources** | §3 |
| Code blocks survive intact | **Pass** | Seeded property test over 25 generated documents (`test_code_blocks_are_never_split`): every block up to 1,200 tokens appears intact in exactly one chunk, and larger ones reconstruct line-for-line. Spot checks on real chunks, e.g. the Kubernetes `pods/simple-pod.yaml` example and PostgreSQL `pg_hba.conf` listings. |
| Re-running `update` on unchanged sources re-embeds 0 chunks | **Pass** | An unchanged re-run processed 0 documents and embedded 0 chunks in 2.5 s. Stronger evidence: after the parser-v3 bump, **all 22,433 existing chunks were re-chunked and only 2 needed new vectors** (both from the Helm docs the change affected). Everything else came from the `sha256(model, header+text)` cache. |
| ADR-003 gates | 1 pass · 2 **fail** · 3–4 move to Phase 2 | §5 |

## 3. Knowledge base

| Source | Parser | Licence | Files | Chunks | Redistributable |
|---|---|---|---|---|---|
| kubernetes-docs (v1.37) | Markdown/Hugo | CC-BY-4.0 | 1,522 | 9,819 | yes |
| tldr-pages | Markdown/tldr | CC-BY-4.0 | 7,283 | 7,283 | yes |
| postgresql-docs (19) | DocBook SGML | PostgreSQL | 387 | 5,306 | yes |
| systemd-man | DocBook XML | LGPL-2.1+ | 312 | 2,834 | needs legal review |
| owasp-cheatsheets | Markdown | CC-BY-SA-4.0 | 142 | 2,709 | yes (share-alike family) |
| docker-docs | Markdown/Hugo | Apache-2.0 | 297 | 2,619 | yes |
| nginx-docs | nginx XML | unconfirmed | 153 | 1,584 | **no** until legal review |
| opentofu-docs | Markdown/Docusaurus | MPL-2.0 | 311 | 1,359 | needs legal review |
| traefik-docs | Markdown/MkDocs | MIT | 162 | 1,257 | yes |
| helm-docs | Markdown/Docusaurus | MIT | 125 | 749 | yes |
| prometheus-docs | Markdown | Apache-2.0 | 30 | 487 | yes |
| openssh-man | mdoc | BSD-style | 15 | 219 | yes |
| local-man | man/mdoc | per package | — | — | never (local-only) |
| **Total** | | | **10,739** | **36,225** | |

`local-man` is skipped on this Windows host because there are no man pages. It was validated separately on **536 real Ubuntu 24.04 man pages** (coreutils, iproute2, procps, iptables, lsof and others), extracted from a throwaway container: **0 parse errors**, 4,334 chunks in 5.8 s.

Not yet ingested from the MVP list:

| Source | Needs |
|---|---|
| GitHub Actions docs | Liquid templating with YAML reusables |
| Git documentation | an AsciiDoc parser |
| NIST SP 800-123/190 | PDF text extraction |

## 4. What was built

| Component | Notes |
|---|---|
| Source registry (`knowledge/sources/*.toml`) | Licence fields are mandatory (SPDX, attribution, redistributable, share-alike, review status). https-only git, branch-name validation, and URL templates that never invent URLs. |
| Fetchers | Blobless, shallow, **sparse-index** git checkouts pinned by commit in `knowledge.lock`, plus a local fetcher. Symlinks are never followed. No HTTP crawler exists. |
| Parsers | **Markdown** in plain, Hugo (shortcodes, `code_sample` inlining, version params from the docs' own `hugo.toml`), Docusaurus (Tabs, `raw-loader` code inlining), MkDocs (admonitions) and tldr flavours. **man(7) + mdoc(7)** roff. **DocBook** for PostgreSQL SGML and systemd XML. **nginx.org XML**, with one section per directive carrying Syntax/Default/Context. All parsing is static and never runs site tooling. XML DOCTYPEs are stripped and entity declarations rejected. |
| Chunker | Structure-aware with heading-path context headers. Code blocks are atomic, apart from the oversized-block exception above. It extracts commands (console prompts vs output, continuations) and classifies chunk type, warnings and requires-root. |
| Dedup | Exact sha256 matching plus MinHash/LSH near-duplicate detection (Jaccard ≥ 0.9, within the same software). |
| Store | One SQLite file: two FTS5 indexes (prose, and code identifiers such as `--force` and `proxy_pass`), the embedding cache, and generation-named `.npy` vector files behind an atomically replaced pointer. |
| Embeddings | ONNX Runtime with no PyTorch. Model files are pinned by revision and SHA-256. Mixing models is refused. |
| CLI | `ingest`, `update`, `sources`, `knowledge`, `version`, with `--json` output. |
| Quality | 92 tests (91 run on Windows). ruff, mypy `--strict`, bandit and pip-audit are clean. CI is defined for Linux, macOS and Windows on Python 3.11–3.13. |

## 5. Measurements

| What | Result |
|---|---|
| ONNX vs PyTorch embeddings (granite-small-r2, bge-small) | cosine 1.0 / 1.0 (ADR-003 gate 1 **pass**) |
| Embedding throughput, 256 sampled chunks (~196 tokens) | 2 threads: granite 6.2, bge 8.8 chunks/s · 12 threads: 15–18 chunks/s |
| Embedding throughput, real full build (12 threads) | **~4–6 chunks/s**: documentation chunks are longer than the sample, and granite's window is 1,024 tokens |
| 2-vCPU build time for ~36k chunks | several hours (*estimate*) → ADR-003 gate 2 **fail** |
| Embedder RSS | 2.2 GB (batch 32, ORT arena on) → ~290 MB benchmark / ~780 MB during a full build (batch 8, arena off) |
| Parse and chunk time (all 12 sources, excluding embedding) | a few minutes; 536 man pages took 5.8 s |
| No-op re-ingest of 7 sources | 2.5 s |

## 6. Problems found and fixed

| Problem | Fix |
|---|---|
| Embedder used 2–4 GB RAM | batch 8, ONNX arena off |
| 12k-token chunks (Traefik options table, Prometheus sample config) | split above 1,200 tokens at row or top-level-key boundaries; header repeated |
| Git for Windows rejected a whole checkout because systemd has test files with `:` in their names | `--sparse-index`; regression test |
| A memory-mapped `vectors.npy` cannot be replaced on Windows while a reader holds it | generation-named files plus an atomic pointer |
| `# comment` lines in bash blocks were taken for root prompts; continuation lines kept their indentation | command extraction fixed; parametrised tests |
| `&ldquo;` inside XML attributes broke parsing | entity substitutions are XML-escaped |
| Symlinked and `.so` alias man pages | skipped, since their targets are indexed under their own names |
| Hugo `_index.md` section pages were excluded but hold real content (e.g. Docker's "Networking overview") | included |

## 7. Open items and risks

- **Build speed on small hosts** (R2 in the Phase 0 report). Options, to be measured in Phase 2:
  - a 512-token embedding window;
  - bge-small (~40% faster at 2 threads);
  - prebuilt vectors for redistributable sources (ADR-009 packs).
- **Legal review needed before any pack:** nginx docs text, MPL (OpenTofu) and LGPL (systemd) docs, and the share-alike OWASP pack.
- **Ingest-time injection heuristics** ([security-model.md](docs/security/security-model.md) §6) are not implemented yet. They are scheduled with the answer-side controls in Phase 3.
- `DEVOPSLLM_OFFLINE` is honoured by the fetchers and model loader but has no network-namespace test in CI yet.

## 8. Next: Phase 2 (retrieval)

1. Build the DevOpsBench retrieval split: questions with gold sources and chunks, drawn from the 12 ingested sources.
2. Implement retrieval: BM25 over both FTS5 indexes, exact dense search, RRF, the MiniLM cross-encoder reranker, query analysis, filters, and `devopsllm search --explain`.
3. Settle the open embedding questions by measurement: granite vs bge recall@10 (ADR-003 gate 4), the 512 vs 1,024 window, and reranker latency (gate 3).
4. Exit criterion: hybrid retrieval beats BM25-only and dense-only on recall@10, with p95 retrieval under 500 ms.
