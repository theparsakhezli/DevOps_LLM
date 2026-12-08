"""SQLite knowledge store (ADR-002).

One file holds sources, documents, chunks, the embedding cache and two FTS5 indexes:
  * chunks_fts        — prose tokenizer (unicode61): heading path + body
  * chunks_fts_ident  — identifier tokenizer that keeps '-', '_', '.', ':' and '/' inside
                        tokens, over extracted commands and code identifiers, so that
                        `--force`, `proxy_pass`, `kube-proxy` match exactly.
Both are external-content tables kept in sync by triggers.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from devopsllm.core.types import Chunk, DocumentRecord, LicenseInfo

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS sources (
  source_id       TEXT PRIMARY KEY,
  name            TEXT NOT NULL,
  ref             TEXT NOT NULL,
  fetched_at      TEXT NOT NULL,
  license_spdx    TEXT NOT NULL,
  attribution     TEXT NOT NULL,
  redistributable INTEGER NOT NULL,
  share_alike     INTEGER NOT NULL,
  local_only      INTEGER NOT NULL,
  doc_count       INTEGER NOT NULL DEFAULT 0,
  chunk_count     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS documents (
  doc_id       TEXT PRIMARY KEY,
  source_id    TEXT NOT NULL REFERENCES sources(source_id),
  path         TEXT NOT NULL,
  title        TEXT NOT NULL,
  url          TEXT NOT NULL,
  software     TEXT NOT NULL,
  version      TEXT NOT NULL,
  category     TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  meta_json    TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS documents_source ON documents(source_id);

CREATE TABLE IF NOT EXISTS chunks (
  id             INTEGER PRIMARY KEY,
  chunk_id       TEXT NOT NULL UNIQUE,
  doc_id         TEXT NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
  ordinal        INTEGER NOT NULL,
  heading_path   TEXT NOT NULL,
  context_header TEXT NOT NULL,
  text           TEXT NOT NULL,
  idents         TEXT NOT NULL,
  chunk_type     TEXT NOT NULL,
  commands_json  TEXT NOT NULL,
  code_langs     TEXT NOT NULL,
  has_warning    INTEGER NOT NULL,
  requires_root  INTEGER NOT NULL,
  token_count    INTEGER NOT NULL,
  content_hash   TEXT NOT NULL,
  embed_key      TEXT NOT NULL,
  minhash        BLOB,
  dup_of         INTEGER
);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id);
CREATE INDEX IF NOT EXISTS chunks_hash ON chunks(content_hash);
CREATE INDEX IF NOT EXISTS chunks_embed_key ON chunks(embed_key);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  heading_path, text, content='chunks', content_rowid='id',
  tokenize = "unicode61 remove_diacritics 2"
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts_ident USING fts5(
  idents, content='chunks', content_rowid='id',
  tokenize = "unicode61 remove_diacritics 0 tokenchars '-_.:/'"
);

CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, heading_path, text) VALUES (new.id, new.heading_path, new.text);
  INSERT INTO chunks_fts_ident(rowid, idents) VALUES (new.id, new.idents);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, heading_path, text)
    VALUES ('delete', old.id, old.heading_path, old.text);
  INSERT INTO chunks_fts_ident(chunks_fts_ident, rowid, idents)
    VALUES ('delete', old.id, old.idents);
END;

-- embedding cache keyed by sha256(model_id + index_text): unchanged chunks are never re-embedded
CREATE TABLE IF NOT EXISTS embeddings (
  embed_key TEXT PRIMARY KEY,
  model     TEXT NOT NULL,
  dim       INTEGER NOT NULL,
  vector    BLOB NOT NULL
);
"""

_IDENT_RE = re.compile(r"(?:--?[A-Za-z][\w-]*|[A-Za-z_][\w.:/-]*[\w])")


def identifiers_for(chunk: Chunk) -> str:
    """Identifier field: command lines + identifier-like tokens from code blocks."""
    parts: list[str] = list(chunk.commands)
    for m in re.finditer(r"```[^\n]*\n(.*?)```", chunk.text, re.S):
        parts.extend(_IDENT_RE.findall(m.group(1)))
    parts.extend(re.findall(r"`([^`\n]{1,80})`", chunk.text))
    seen: set[str] = set()
    out = []
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return "\n".join(out)


@dataclass(frozen=True)
class SourceRow:
    source_id: str
    name: str
    ref: str
    fetched_at: str
    license_spdx: str
    redistributable: bool
    local_only: bool
    doc_count: int
    chunk_count: int


class KnowledgeStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA synchronous = NORMAL")
        self.conn.executescript(_SCHEMA)
        cur = self.conn.execute("SELECT value FROM meta WHERE key='schema_version'")
        row = cur.fetchone()
        if row is None:
            self.conn.execute(
                "INSERT INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
            )
            self.conn.commit()
        elif int(row["value"]) != SCHEMA_VERSION:
            raise RuntimeError(
                f"knowledge base schema v{row['value']} != v{SCHEMA_VERSION}; "
                "run `devopsllm reindex`"
            )

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            yield self.conn
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    # ----------------------------------------------------------------- meta

    def get_meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return None if row is None else str(row["value"])

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

    # ----------------------------------------------------------------- sources

    def upsert_source(
        self,
        source_id: str,
        name: str,
        ref: str,
        fetched_at: str,
        lic: LicenseInfo,
        local_only: bool,
    ) -> None:
        self.conn.execute(
            """INSERT INTO sources(source_id, name, ref, fetched_at, license_spdx, attribution,
                                   redistributable, share_alike, local_only)
               VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(source_id) DO UPDATE SET name=excluded.name, ref=excluded.ref,
                 fetched_at=excluded.fetched_at, license_spdx=excluded.license_spdx,
                 attribution=excluded.attribution, redistributable=excluded.redistributable,
                 share_alike=excluded.share_alike, local_only=excluded.local_only""",
            (
                source_id,
                name,
                ref,
                fetched_at,
                lic.spdx,
                lic.attribution,
                int(lic.redistributable),
                int(lic.share_alike),
                int(local_only),
            ),
        )

    def refresh_source_counts(self, source_id: str) -> None:
        self.conn.execute(
            """UPDATE sources SET
                 doc_count = (SELECT COUNT(*) FROM documents WHERE source_id=?),
                 chunk_count = (SELECT COUNT(*) FROM chunks c JOIN documents d ON c.doc_id=d.doc_id
                                WHERE d.source_id=?)
               WHERE source_id=?""",
            (source_id, source_id, source_id),
        )

    def list_sources(self) -> list[SourceRow]:
        rows = self.conn.execute("SELECT * FROM sources ORDER BY source_id").fetchall()
        return [
            SourceRow(
                r["source_id"],
                r["name"],
                r["ref"],
                r["fetched_at"],
                r["license_spdx"],
                bool(r["redistributable"]),
                bool(r["local_only"]),
                r["doc_count"],
                r["chunk_count"],
            )
            for r in rows
        ]

    def delete_source(self, source_id: str) -> None:
        self.conn.execute(
            "DELETE FROM chunks WHERE doc_id IN (SELECT doc_id FROM documents WHERE source_id=?)",
            (source_id,),
        )
        self.conn.execute("DELETE FROM documents WHERE source_id=?", (source_id,))
        self.conn.execute("DELETE FROM sources WHERE source_id=?", (source_id,))

    # ----------------------------------------------------------------- documents

    def document_hashes(self, source_id: str) -> dict[str, str]:
        rows = self.conn.execute(
            "SELECT doc_id, content_hash FROM documents WHERE source_id=?", (source_id,)
        )
        return {r["doc_id"]: r["content_hash"] for r in rows}

    def replace_document(
        self,
        doc: DocumentRecord,
        chunks: list[Chunk],
        embed_keys: list[str],
        minhashes: list[bytes],
    ) -> None:
        self.conn.execute("DELETE FROM chunks WHERE doc_id=?", (doc.doc_id,))
        self.conn.execute(
            """INSERT INTO documents(doc_id, source_id, path, title, url, software, version,
                                     category, content_hash, meta_json)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(doc_id) DO UPDATE SET source_id=excluded.source_id, path=excluded.path,
                 title=excluded.title, url=excluded.url, software=excluded.software,
                 version=excluded.version, category=excluded.category,
                 content_hash=excluded.content_hash, meta_json=excluded.meta_json""",
            (
                doc.doc_id,
                doc.source_id,
                doc.path,
                doc.title,
                doc.url,
                doc.software,
                doc.version,
                doc.category,
                doc.content_hash,
                json.dumps(doc.meta, sort_keys=True),
            ),
        )
        self.conn.executemany(
            """INSERT INTO chunks(chunk_id, doc_id, ordinal, heading_path, context_header, text,
                                  idents, chunk_type, commands_json, code_langs, has_warning,
                                  requires_root, token_count, content_hash, embed_key, minhash)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                (
                    c.chunk_id,
                    c.doc_id,
                    c.ordinal,
                    " › ".join(c.heading_path),
                    c.context_header,
                    c.text,
                    identifiers_for(c),
                    c.chunk_type.value,
                    json.dumps(c.commands),
                    ",".join(c.code_langs),
                    int(c.has_warning),
                    int(c.requires_root),
                    c.token_count,
                    c.content_hash,
                    ek,
                    mh,
                )
                for c, ek, mh in zip(chunks, embed_keys, minhashes, strict=True)
            ],
        )

    def delete_documents(self, doc_ids: Iterable[str]) -> int:
        n = 0
        for d in doc_ids:
            self.conn.execute("DELETE FROM chunks WHERE doc_id=?", (d,))
            n += self.conn.execute("DELETE FROM documents WHERE doc_id=?", (d,)).rowcount
        return n

    # ----------------------------------------------------------------- dedup

    def chunks_for_dedup(self) -> list[sqlite3.Row]:
        """All chunks in canonical-priority order (caller supplies source priorities)."""
        return self.conn.execute(
            """SELECT c.id, c.content_hash, c.minhash, d.software, d.source_id, d.doc_id
               FROM chunks c JOIN documents d ON c.doc_id = d.doc_id
               ORDER BY d.source_id, d.doc_id, c.ordinal"""
        ).fetchall()

    def set_duplicates(self, dup_of: dict[int, int]) -> None:
        self.conn.execute("UPDATE chunks SET dup_of = NULL")
        self.conn.executemany(
            "UPDATE chunks SET dup_of=? WHERE id=?", [(canon, dup) for dup, canon in dup_of.items()]
        )

    # ----------------------------------------------------------------- embeddings

    def missing_embeddings(self) -> list[tuple[str, str]]:
        """(embed_key, index_text) for canonical chunks whose vector is not cached."""
        rows = self.conn.execute(
            """SELECT c.embed_key, c.context_header, c.text FROM chunks c
               LEFT JOIN embeddings e ON e.embed_key = c.embed_key
               WHERE c.dup_of IS NULL AND e.embed_key IS NULL
               GROUP BY c.embed_key"""
        ).fetchall()
        return [(r["embed_key"], f"{r['context_header']}\n\n{r['text']}") for r in rows]

    def put_embeddings(self, model: str, items: list[tuple[str, bytes]], dim: int) -> None:
        self.conn.executemany(
            "INSERT OR REPLACE INTO embeddings(embed_key, model, dim, vector) VALUES (?,?,?,?)",
            [(k, model, dim, v) for k, v in items],
        )

    def iter_index_vectors(self, model: str) -> Iterator[tuple[str, bytes]]:
        """(embed_key, vector) for every distinct text that has a canonical chunk."""
        cur = self.conn.execute(
            """SELECT e.embed_key, e.vector FROM embeddings e
               WHERE e.model = ? AND e.embed_key IN
                     (SELECT embed_key FROM chunks WHERE dup_of IS NULL)
               ORDER BY e.embed_key""",
            (model,),
        )
        for r in cur:
            yield str(r["embed_key"]), bytes(r["vector"])

    def prune_embeddings(self) -> int:
        return self.conn.execute(
            "DELETE FROM embeddings WHERE embed_key NOT IN (SELECT embed_key FROM chunks)"
        ).rowcount

    # ----------------------------------------------------------------- stats / lookup

    def stats(self) -> dict[str, int]:
        q = self.conn.execute
        return {
            "sources": q("SELECT COUNT(*) FROM sources").fetchone()[0],
            "documents": q("SELECT COUNT(*) FROM documents").fetchone()[0],
            "chunks": q("SELECT COUNT(*) FROM chunks").fetchone()[0],
            "duplicate_chunks": q(
                "SELECT COUNT(*) FROM chunks WHERE dup_of IS NOT NULL"
            ).fetchone()[0],
            "embeddings": q("SELECT COUNT(*) FROM embeddings").fetchone()[0],
        }

    def get_chunk(self, chunk_id: str) -> sqlite3.Row | None:
        row: sqlite3.Row | None = self.conn.execute(
            """SELECT c.*, d.title, d.url, d.software, d.version, d.source_id, s.license_spdx,
                      s.attribution
               FROM chunks c JOIN documents d ON c.doc_id=d.doc_id
               JOIN sources s ON s.source_id=d.source_id WHERE c.chunk_id=?""",
            (chunk_id,),
        ).fetchone()
        return row
