# Knowledge Model: documents, chunks and metadata

Status: Phase 0 draft · Last updated: 2026-11-30

DevOps knowledge is unlike generic prose. The most valuable parts are **code blocks, command lines, config snippets, flags, warnings, and version qualifiers**. The knowledge model is designed so ingestion never destroys these, and retrieval can filter and boost on them.

## 1. Entities

```text
Source (1) ──< Document (N) ──< Section (N, tree) ──< Chunk (N)
                                                 └──< CodeBlock (N, referenced by chunks)
```

### Source

A registry entry in `knowledge/sources/<id>.toml`, versioned in git:

```toml
id            = "docker-docs"
name          = "Docker Documentation"
homepage      = "https://docs.docker.com/"
fetch.type    = "git"                      # git | tarball | http-sitemap | local
fetch.url     = "https://github.com/docker/docs.git"
fetch.ref     = "<pinned commit sha>"      # updated by `devopsllm update`, recorded in knowledge.lock
fetch.include = ["content/**/*.md"]
fetch.exclude = ["content/reference/api/**"]
parser        = "markdown-hugo"
license.spdx  = "Apache-2.0"              # verified per source; see docs/research/licensing.md
license.attribution = "© Docker Inc. Licensed under Apache-2.0."
license.redistributable = true            # may we ship chunks in a prebuilt pack?
license.share_alike = false
software      = "docker"
category      = "containers"
version.strategy = "latest"                # latest | per-branch | per-tag
url_template  = "https://docs.docker.com/{path}"   # maps file path → canonical URL for citations
```

### Document

One logical page: a file in a repo, or a man page.

| Field | Example | Notes |
|---|---|---|
| `doc_id` | `docker-docs:engine/network/drivers/bridge` | stable, derived from source + path |
| `source_id` | `docker-docs` | |
| `title` | `Bridge network driver` | |
| `url` | canonical public URL | used in citations; never invented |
| `path` | repo-relative path | |
| `software` / `version` / `doc_version` | `docker` / `28` / `latest@<sha>` | version extracted from front-matter, path or branch |
| `category` / `subcategory` | `containers` / `networking` | from a source-level default plus a path-rule mapping |
| `platforms` | `["linux"]` | from front-matter or heuristics |
| `language` | `en` | MVP is English-only |
| `license` (SPDX), `attribution`, `redistributable`, `share_alike` | | inherited from source, overridable per path |
| `retrieved_at` | ISO-8601 | |
| `source_ref` | git sha / tarball sha256 | provenance |
| `content_hash` | sha256 of normalised text | drives incremental updates |

### Section

A node in the heading tree (`h1 > h2 > h3`, man page `NAME/SYNOPSIS/OPTIONS/EXAMPLES`, RST sections). Each section keeps its **heading path** (`Docker › Networking › Bridge › Manage a user-defined bridge`), which becomes the chunk breadcrumb.

### Chunk (the retrieval unit)

| Field | Purpose |
|---|---|
| `chunk_id` | `doc_id#section-slug#n`, stable across rebuilds if the content is unchanged |
| `text` | the chunk body. **Code blocks are atomic** and never split. A code block larger than the chunk budget becomes its own chunk with the preceding paragraph attached as context. |
| `context_header` | deterministic header prepended for embedding and BM25: `"{source name} › {heading path} ({software} {version})"`. An optional LLM-written "contextual retrieval" summary is a later experiment, measured before adoption. |
| `chunk_type` | `prose` \| `procedure` (ordered steps) \| `command-reference` (man OPTIONS, CLI reference) \| `config-reference` \| `example` \| `warning` \| `troubleshooting` \| `concept` |
| `commands` | list of command lines extracted from code blocks and inline code: `[{"argv0": "ss", "line": "ss -lntp", "lang": "console"}]` |
| `code_langs` | `["bash","yaml","nginx"]` |
| `has_warning` | true if admonitions (`> [!WARNING]`, `.. warning::`, `CAUTION`) are present. Warning text is kept in the chunk. |
| `requires_root` | heuristic: `sudo` in examples or "as root" in text |
| `parent_section_id` | small-to-big expansion: retrieve a chunk, optionally send the whole section |
| `prev_id` / `next_id` | neighbour expansion for procedures |
| `token_count` | for context budgeting |
| `content_hash` | dedup and incremental updates |
| `embedding_model` | the model id plus revision used. Changing the model forces a re-embed. |

## 2. Why these fields

| Field | Used by |
|---|---|
| `commands`, `argv0` | grounding check (is a suggested command present in cited context?), the lexical boost for exact tool names, `search --command ss` |
| `chunk_type` | routing: command queries boost `command-reference`/`example`, troubleshooting queries boost `troubleshooting`/`procedure` |
| `software`, `version` | `--platform kubernetes --version 1.35` filters; version-conflict detection in confidence scoring |
| `has_warning`, `requires_root` | the answer's warning section; the risk classifier's context |
| `license`, `redistributable` | knowledge-pack export filter; the attribution block in citations |
| heading path | citation display ("Docker docs › Networking › Bridge"); BM25 field boost |

## 3. Normalised intermediate format

Every parser (Markdown/Hugo, MkDocs, RST/Sphinx, AsciiDoc, man/roff, DocBook/SGML, texinfo, nginx XML) emits the same **normalised document AST** before chunking:

```text
Document
 ├─ meta {title, url, version, front_matter…}
 └─ blocks: [Heading(level, text) | Paragraph(text) | CodeBlock(lang, text, caption)
            | List(items) | Table(rows) | Admonition(kind, blocks) | DefinitionList(term, blocks)]
```

The chunker works only on this AST, so chunking logic is written once and tested once. Parsers do static parsing only and never execute doc-build tooling (Sphinx extensions, MkDocs plugins, Hugo shortcodes). Unknown shortcodes are stripped with their inner text kept. Hugo/Docusaurus "include" directives are resolved from the local checkout when possible and logged otherwise.

## 4. Chunking rules

1. Split on section boundaries first, then by token budget (target ~350 tokens, max ~600). Budgets use a model-independent estimate, so chunking does not change when the embedding model does.
2. Never split inside a code block, table row, list item or admonition. **The single exception** is blocks above `atomic_max_tokens` (default 1,200), which in practice are huge reference tables and whole sample config files (e.g. a 12k-token Traefik options table, the full Prometheus sample config). A single chunk that size would exceed the embedder's window and the LLM's context budget. Tables split between rows with the header row repeated in every piece. Code splits at top-level lines (YAML keys) and is re-fenced with the same info string. Each piece after the first starts with `(continued)`. Lines are never lost or reordered; a property test checks this.
3. A procedure (ordered list with code) stays together up to the max. Beyond that it is split between steps, and the step numbers and procedure title are repeated in the header.
4. A man page gets a NAME+SYNOPSIS+DESCRIPTION chunk, one chunk per OPTION group (by heading or alphabetically ~8 options), and an EXAMPLES chunk.
5. Tiny sections (< 40 tokens) merge into their parent or next sibling.
6. The context header is prepended for indexing but stored separately, so citation excerpts stay clean.

These numbers are starting points, to be tuned on DevOpsBench retrieval recall rather than set by intuition.

## 5. Deduplication

- **Exact:** sha256 of normalised chunk text. Identical chunks across versions or sources are stored once, with multiple `(doc, version)` back-references.
- **Near-duplicate:** MinHash (character 5-shingles, 128 perms) with LSH at Jaccard ≥ 0.9 within the same software. Keep the chunk from the newest version or the more authoritative source (source priority in the registry), and record the alias.
- Boilerplate (nav text, "Edit this page", licence footers) is removed by per-source cleaner rules before hashing.

## 6. Incremental updates

```text
fetch (git fetch + checkout new pinned sha) → list changed files (git diff --name-status old..new)
  → parse changed docs → content_hash per doc
     unchanged → skip
     changed   → re-chunk → per-chunk hash → embed only new/changed chunks
     deleted   → tombstone doc + chunks; remove from FTS + vector index
  → write knowledge.lock (source → sha, counts) → update report (added/changed/removed per source)
```

Non-git sources use per-file hashes (and HTTP `ETag`/`Last-Modified` for sitemap sources). Changing the embedding model invalidates all vectors. That is detected via `embedding_model` and requires an explicit `devopsllm reindex`.
