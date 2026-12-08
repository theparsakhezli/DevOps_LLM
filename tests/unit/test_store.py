from __future__ import annotations

from pathlib import Path

import numpy as np

from devopsllm.core.types import Chunk, ChunkType, DocumentRecord, LicenseInfo, sha256_text
from devopsllm.store.db import KnowledgeStore, identifiers_for
from devopsllm.store.vectors import build_vector_index, load_vector_index

LIC = LicenseInfo(spdx="MIT", attribution="Demo", redistributable=True)


def _chunk(doc_id: str, i: int, text: str, commands: list[str] | None = None) -> Chunk:
    return Chunk(
        chunk_id=f"{doc_id}#{i}",
        doc_id=doc_id,
        ordinal=i,
        heading_path=["Nginx", "Proxy"],
        context_header="Demo › Nginx › Proxy",
        text=text,
        chunk_type=ChunkType.PROSE,
        commands=commands or [],
        code_langs=[],
        has_warning=False,
        requires_root=False,
        token_count=10,
    )


def _doc(doc_id: str) -> DocumentRecord:
    return DocumentRecord(
        doc_id=doc_id,
        source_id="demo",
        path=f"{doc_id}.md",
        title="T",
        url="https://e.org/x",
        software="nginx",
        version="1",
        category="web",
        content_hash="h",
    )


def _store(tmp_path: Path) -> KnowledgeStore:
    s = KnowledgeStore(tmp_path / "k.db")
    with s.transaction():
        s.upsert_source("demo", "Demo", "abc", "2026-11-30T00:00:00+00:00", LIC, False)
    return s


def _fts(s: KnowledgeStore, table: str, q: str) -> list[str]:
    rows = s.conn.execute(
        f"SELECT c.chunk_id FROM {table} f JOIN chunks c ON c.id=f.rowid WHERE {table} MATCH ? ORDER BY rank",
        (q,),
    ).fetchall()
    return [r[0] for r in rows]


def test_identifier_field() -> None:
    c = _chunk(
        "d",
        0,
        "Use `proxy_pass` here.\n\n```nginx\nproxy_pass http://app:8080;\n```",
        ["git push --force-with-lease"],
    )
    idents = identifiers_for(c)
    assert "proxy_pass" in idents and "git push --force-with-lease" in idents


def test_replace_and_fts_sync(tmp_path: Path) -> None:
    s = _store(tmp_path)
    with s.transaction():
        s.replace_document(
            _doc("d1"), [_chunk("d1", 0, "Configure `proxy_pass` for upstreams.")], ["k1"], [b""]
        )
        s.replace_document(
            _doc("d2"),
            [_chunk("d2", 0, "Run git push carefully.", ["git push --force"])],
            ["k2"],
            [b""],
        )
    assert _fts(s, "chunks_fts_ident", '"proxy_pass"') == ["d1#0"]
    assert _fts(s, "chunks_fts_ident", '"--force"') == ["d2#0"]
    assert _fts(s, "chunks_fts", "upstreams") == ["d1#0"]
    # replacing a document removes its old chunks from both FTS indexes
    with s.transaction():
        s.replace_document(_doc("d1"), [_chunk("d1", 0, "Totally different words.")], ["k3"], [b""])
    assert _fts(s, "chunks_fts", "upstreams") == []
    assert _fts(s, "chunks_fts_ident", '"proxy_pass"') == []
    with s.transaction():
        assert s.delete_documents(["d2"]) == 1
    assert _fts(s, "chunks_fts_ident", '"--force"') == []
    s.close()


def test_embedding_cache_and_vector_index(tmp_path: Path) -> None:
    ka, kb = sha256_text("a"), sha256_text("b") + ""
    kb = "00" + kb[2:-2] + "00"  # leading/trailing zero bytes must survive the round trip
    s = _store(tmp_path)
    with s.transaction():
        s.replace_document(
            _doc("d1"),
            [_chunk("d1", 0, "alpha"), _chunk("d1", 1, "beta")],
            [ka, kb],
            [b"", b""],
        )
    assert sorted(k for k, _ in s.missing_embeddings()) == sorted([ka, kb])
    v = np.eye(4, dtype="<f4")
    with s.transaction():
        s.put_embeddings("m@1", [(ka, v[0].tobytes()), (kb, v[1].tobytes())], 4)
    assert s.missing_embeddings() == []
    assert build_vector_index(s, tmp_path, "m@1", 4) == 2
    idx = load_vector_index(tmp_path)
    assert idx is not None and idx.dim == 4
    hits = idx.search(v[1], k=2)
    assert hits[0][0] == kb and abs(hits[0][1] - 1.0) < 1e-6
    assert idx.search(v[1], k=2, mask=idx.mask_for({ka}))[0][0] == ka
    # re-chunking changes row ids, but the key still resolves to the same text
    with s.transaction():
        s.replace_document(
            _doc("d1"), [_chunk("d1", 0, "alpha"), _chunk("d1", 1, "beta")], [ka, kb], [b"", b""]
        )
    row = s.conn.execute("SELECT text FROM chunks WHERE embed_key=?", (kb,)).fetchone()
    assert row[0] == "beta"
    s.close()
