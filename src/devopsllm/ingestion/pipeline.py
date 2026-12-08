"""Ingestion pipeline: registry → fetch → parse → clean → chunk → dedup → embed → index.

Incremental by construction:
  * a document whose content hash (raw bytes + parser version + recipe options) is
    unchanged is skipped entirely;
  * changed documents are re-chunked, but chunk vectors come from the embedding cache
    keyed by sha256(model, index text), so only genuinely new text is embedded;
  * documents that disappeared upstream are deleted (and drop out of both indexes).
"""

from __future__ import annotations

import json
import re
import time
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import numpy as np

from devopsllm.core.config import Settings
from devopsllm.core.types import DocumentRecord, sha256_text
from devopsllm.embeddings.onnx import Embedder
from devopsllm.ingestion.chunker import ChunkerConfig, chunk_document
from devopsllm.ingestion.dedup import (
    find_near_duplicates,
    minhash,
    signature_from_bytes,
    signature_to_bytes,
)
from devopsllm.ingestion.fetchers import FetchError, FetchResult, fetch
from devopsllm.ingestion.parsers import PARSER_VERSION, parse_file, read_source_text
from devopsllm.ingestion.registry import SourceSpec
from devopsllm.store.db import KnowledgeStore
from devopsllm.store.vectors import build_vector_index, load_vector_index

Log = Callable[[str], None]

MAX_FILE_BYTES = 4 * 1024 * 1024


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


# --------------------------------------------------------------------------- lockfile


class Lockfile:
    """knowledge.lock — the exact upstream revision of every ingested source."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, dict[str, str]] = {}
        if path.exists():
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.data = dict(raw.get("sources", {}))

    def ref(self, source_id: str) -> str | None:
        entry = self.data.get(source_id)
        return entry.get("ref") if entry else None

    def set(self, spec: SourceSpec, ref: str) -> None:
        self.data[spec.id] = {
            "ref": ref,
            "url": spec.fetch.url or ",".join(spec.fetch.paths),
            "updated_at": _now(),
        }

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = {"version": 1, "sources": dict(sorted(self.data.items()))}
        self.path.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- reports


@dataclass
class SourceReport:
    source_id: str
    ref: str = ""
    previous_ref: str | None = None
    files: int = 0
    added: int = 0
    changed: int = 0
    unchanged: int = 0
    removed: int = 0
    chunks_written: int = 0
    skipped: str = ""
    errors: list[str] = field(default_factory=list)


@dataclass
class IngestReport:
    sources: list[SourceReport] = field(default_factory=list)
    duplicate_chunks: int = 0
    embedded: int = 0
    vectors: int = 0
    pruned_embeddings: int = 0
    embedding_model: str = ""
    seconds: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return {
            "sources": [s.__dict__ for s in self.sources],
            "duplicate_chunks": self.duplicate_chunks,
            "embedded": self.embedded,
            "vectors": self.vectors,
            "pruned_embeddings": self.pruned_embeddings,
            "embedding_model": self.embedding_model,
            "seconds": round(self.seconds, 2),
        }


# --------------------------------------------------------------------------- helpers


def doc_id_for(spec: SourceSpec, rel_path: str) -> str:
    p = PurePosixPath(rel_path)
    name = p.name
    for suf in (".gz", ".md", ".mdx"):
        name = name.removesuffix(suf)
    return f"{spec.id}:{(p.parent / name).as_posix().lstrip('./')}"


def _make_resolver(root: Path, doc_dir: Path, dirs: list[str]) -> Callable[[str], str | None]:
    root_r = root.resolve()

    def resolve(ref: str) -> str | None:
        for base in [*(root / d for d in dirs), doc_dir]:
            cand = (base / ref.lstrip("/")).resolve()
            if not cand.is_relative_to(root_r):  # never read outside the checkout
                continue
            if cand.is_file() and cand.stat().st_size <= MAX_FILE_BYTES:
                return cand.read_text(encoding="utf-8", errors="replace")
        return None

    return resolve


def hugo_params(spec: SourceSpec, root: Path) -> tuple[dict[str, str], str]:
    """Shortcode params + effective version. With `options.hugo_config`, the docs' own
    Hugo config supplies the current version (e.g. Kubernetes `version = "v1.37"`), so
    version strings never go stale after `devopsllm update`."""
    params = {str(k): str(v) for k, v in dict(spec.options.get("params", {})).items()}
    version = spec.version
    cfg = spec.options.get("hugo_config")
    if cfg:
        path = (root / str(cfg)).resolve()
        if path.is_relative_to(root.resolve()) and path.is_file():
            with path.open("rb") as fh:
                hp = tomllib.load(fh).get("params", {})
            ver = str(hp.get("version", "")).lstrip("v")
            m = re.fullmatch(r"(\d+)\.(\d+)", ver)
            if m:
                major, minor = int(m.group(1)), int(m.group(2))
                params.setdefault("version", f"v{ver}")
                params.setdefault("currentVersion", ver)
                params.setdefault("latestVersion", ver)
                params.setdefault("prevMinorVersion", f"{major}.{minor - 1}")
                params.setdefault("nextMinorVersion", f"{major}.{minor + 1}")
                version = ver
    return params, version


def _embed_key(model_key: str, header: str, text: str) -> str:
    return sha256_text(f"{model_key}\n{header}\n\n{text}")


# --------------------------------------------------------------------------- per source


def ingest_source(
    spec: SourceSpec,
    fetched: FetchResult,
    store: KnowledgeStore,
    model_key: str,
    log: Log,
    chunker_cfg: ChunkerConfig | None = None,
) -> SourceReport:
    rep = SourceReport(source_id=spec.id, ref=fetched.ref)
    existing = store.document_hashes(spec.id)
    seen: set[str] = set()
    params, version = hugo_params(spec, fetched.roots[0]) if fetched.roots else ({}, spec.version)
    recipe_fp = json.dumps(
        {
            "p": PARSER_VERSION,
            "flavor": spec.flavor,
            "opt": spec.options,
            "v": version,
            "params": params,
            "url": spec.url_template,
            "name": spec.name,
        },
        sort_keys=True,
    )
    resolve_dirs = [str(d) for d in spec.options.get("resolve_dirs", [])]
    with store.transaction():
        store.upsert_source(spec.id, spec.name, fetched.ref, _now(), spec.license, spec.local_only)
    batch = 0
    store.conn.execute("BEGIN")
    try:
        for rel, abs_p in fetched.iter_files(spec):
            rep.files += 1
            doc_id = doc_id_for(spec, rel)
            if doc_id in seen:
                continue  # e.g. same page present as .md and .md.gz
            seen.add(doc_id)
            try:
                if abs_p.stat().st_size > MAX_FILE_BYTES:
                    rep.errors.append(f"{rel}: larger than {MAX_FILE_BYTES} bytes, skipped")
                    continue
                text = read_source_text(spec, abs_p)
            except (OSError, EOFError, ValueError) as e:
                rep.errors.append(f"{rel}: {e}")
                continue
            content_hash = sha256_text(recipe_fp + "\0" + model_key + "\0" + text)
            prev = existing.get(doc_id)
            if prev == content_hash:
                rep.unchanged += 1
                continue
            try:
                root = next(r for r in fetched.roots if abs_p.is_relative_to(r))
                parsed = parse_file(
                    spec, rel, text, _make_resolver(root, abs_p.parent, resolve_dirs), params
                )
                if not parsed.blocks:
                    continue
                chunks = chunk_document(
                    parsed,
                    doc_id=doc_id,
                    doc_path=rel,
                    source_name=spec.name,
                    software=spec.software,
                    version=version,
                    is_man=spec.parser == "man",
                    cfg=chunker_cfg,
                )
            except Exception as e:  # a single malformed page must not abort a source
                rep.errors.append(f"{rel}: parse error: {type(e).__name__}: {e}")
                continue
            if not chunks:
                continue
            doc = DocumentRecord(
                doc_id=doc_id,
                source_id=spec.id,
                path=rel,
                title=parsed.title,
                url=spec.url_for(rel, parsed.meta),
                software=spec.software,
                version=version,
                category=spec.category,
                content_hash=content_hash,
                meta={
                    k: v
                    for k, v in parsed.meta.items()
                    if k in {"description", "man_name", "man_section", "content_type"}
                },
            )
            store.replace_document(
                doc,
                chunks,
                [_embed_key(model_key, c.context_header, c.text) for c in chunks],
                [signature_to_bytes(minhash(c.text)) for c in chunks],
            )
            rep.chunks_written += len(chunks)
            if prev is None:
                rep.added += 1
            else:
                rep.changed += 1
            batch += 1
            if batch % 200 == 0:
                store.conn.commit()
                store.conn.execute("BEGIN")
                log(f"  {spec.id}: {rep.added + rep.changed} documents processed …")
        removed = set(existing) - seen
        rep.removed = store.delete_documents(sorted(removed))
        store.refresh_source_counts(spec.id)
        store.conn.commit()
    except BaseException:
        store.conn.rollback()
        raise
    return rep


# --------------------------------------------------------------------------- global passes


def run_dedup(store: KnowledgeStore, priorities: dict[str, int]) -> int:
    rows = store.chunks_for_dedup()
    rows.sort(key=lambda r: (-priorities.get(r["source_id"], 50), r["doc_id"], r["id"]))
    dup_of: dict[int, int] = {}
    first_by_hash: dict[str, int] = {}
    remaining = []
    for r in rows:
        h = r["content_hash"]
        if h in first_by_hash:
            dup_of[r["id"]] = first_by_hash[h]
        else:
            first_by_hash[h] = r["id"]
            if r["minhash"] is not None:
                remaining.append(
                    (int(r["id"]), str(r["software"]), signature_from_bytes(r["minhash"]))
                )
    dup_of.update(find_near_duplicates(remaining))
    with store.transaction():
        store.set_duplicates(dup_of)
    return len(dup_of)


def run_embedding(store: KnowledgeStore, embedder: Embedder, log: Log, batch: int = 256) -> int:
    missing = store.missing_embeddings()
    if not missing:
        return 0
    log(f"embedding {len(missing)} new chunks with {embedder.model_key} …")
    done = 0
    t0 = time.time()
    for start in range(0, len(missing), batch):
        part = missing[start : start + batch]
        vecs = embedder.embed_documents([t for _, t in part])
        with store.transaction():
            store.put_embeddings(
                embedder.model_key,
                [
                    (k, np.asarray(v, dtype="<f4").tobytes())
                    for (k, _), v in zip(part, vecs, strict=True)
                ],
                embedder.dim,
            )
        done += len(part)
        if done % (batch * 8) == 0 or done == len(missing):
            rate = done / max(time.time() - t0, 1e-6)
            log(f"  embedded {done}/{len(missing)} ({rate:.0f} chunks/s)")
    return done


# --------------------------------------------------------------------------- orchestration


def run_ingest(
    settings: Settings,
    specs: list[SourceSpec],
    all_specs: dict[str, SourceSpec],
    *,
    update: bool,
    embedder: Embedder | None,
    log: Log = lambda _m: None,
    chunker_cfg: ChunkerConfig | None = None,
) -> IngestReport:
    t0 = time.time()
    report = IngestReport()
    lock = Lockfile(settings.lock_path)
    store = KnowledgeStore(settings.db_path)
    model_key = embedder.model_key if embedder else (store.get_meta("embedding_model") or "none")
    try:
        prev_model = store.get_meta("embedding_model")
        if embedder and prev_model and prev_model != embedder.model_key:
            raise RuntimeError(
                f"index was built with {prev_model}; run `devopsllm reindex` to switch to "
                f"{embedder.model_key}"
            )
        for spec in specs:
            pinned = None if update else lock.ref(spec.id)
            log(f"[{spec.id}] fetching ({'latest' if pinned is None else pinned[:12]}) …")
            try:
                fetched = fetch(spec, settings.checkouts_dir, pinned)
            except FetchError as e:
                report.sources.append(SourceReport(source_id=spec.id, skipped=str(e)))
                log(f"[{spec.id}] skipped: {e}")
                continue
            if spec.fetch.type == "local" and not any(r.is_dir() for r in fetched.roots):
                report.sources.append(
                    SourceReport(source_id=spec.id, skipped="no local paths exist on this host")
                )
                log(f"[{spec.id}] skipped: no local paths exist on this host")
                continue
            rep = ingest_source(spec, fetched, store, model_key, log, chunker_cfg)
            rep.previous_ref = lock.ref(spec.id)
            lock.set(spec, fetched.ref)
            lock.save()
            report.sources.append(rep)
            log(
                f"[{spec.id}] {rep.files} files: +{rep.added} ~{rep.changed} ={rep.unchanged} "
                f"-{rep.removed}, {rep.chunks_written} chunks written, {len(rep.errors)} errors"
            )
        changed = any(s.added or s.changed or s.removed for s in report.sources)
        index = load_vector_index(settings.vectors_dir)
        if (
            not changed
            and embedder is not None
            and prev_model == embedder.model_key
            and index is not None
            and index.model == embedder.model_key
            and not store.missing_embeddings()
        ):
            # nothing changed upstream: dedup marks and the vector index are already current
            report.duplicate_chunks = store.stats()["duplicate_chunks"]
            report.vectors = len(index)
            report.embedding_model = embedder.model_key
            report.seconds = time.time() - t0
            log("no changes — knowledge base is up to date")
            return report
        del index  # release the memory-mapped file so a rebuild can replace it (Windows)
        report.duplicate_chunks = run_dedup(store, {s.id: s.priority for s in all_specs.values()})
        if embedder is not None:
            report.embedded = run_embedding(store, embedder, log)
            with store.transaction():
                report.pruned_embeddings = store.prune_embeddings()
                store.set_meta("embedding_model", embedder.model_key)
                store.set_meta("embedding_dim", str(embedder.dim))
                store.set_meta("built_at", _now())
            report.vectors = build_vector_index(
                store, settings.vectors_dir, embedder.model_key, embedder.dim
            )
            report.embedding_model = embedder.model_key
    finally:
        store.close()
    report.seconds = time.time() - t0
    return report
