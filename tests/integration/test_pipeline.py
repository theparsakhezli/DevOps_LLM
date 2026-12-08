"""End-to-end ingestion: git fetch (local repo over file://), parse, chunk, dedup, embed,
index — and the incremental guarantees (Phase 1 exit gate)."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from devopsllm.core.config import Settings
from devopsllm.core.types import LicenseInfo
from devopsllm.ingestion.fetchers import FetchError, fetch_git
from devopsllm.ingestion.pipeline import run_ingest
from devopsllm.ingestion.registry import FetchSpec, SourceSpec
from devopsllm.store.db import KnowledgeStore
from devopsllm.store.vectors import load_vector_index

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

PAGE_A = """---
title: Publishing ports
---

Containers are isolated by default.

## Publish a port

Run this to publish port 80:

```console
$ docker run -p 127.0.0.1:8080:80 nginx
```

> [!WARNING]
> Publishing to 0.0.0.0 exposes the service on every interface.
"""

PAGE_B = """# Logs

```bash
docker logs --tail 100 my-container
```
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit(repo: Path, files: dict[str, str | None], msg: str) -> str:
    for rel, content in files.items():
        p = repo / rel
        if content is None:
            p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def upstream(tmp_path: Path) -> Path:
    repo = tmp_path / "upstream"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "uploadpack.allowFilter", "true")
    _git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    _commit(
        repo, {"docs/ports.md": PAGE_A, "docs/logs.md": PAGE_B, "other/skip.md": "# no"}, "init"
    )
    return repo


def _spec(upstream: Path) -> SourceSpec:
    # Constructed directly: the registry loader only accepts https URLs (by design);
    # file:// is used here to test the fetcher without network access.
    return SourceSpec(
        id="demo-docs",
        name="Demo Docs",
        homepage="",
        software="docker",
        category="containers",
        version="latest",
        fetch=FetchSpec(type="git", url=upstream.as_uri(), branch="main", sparse=("docs",)),
        include=("docs/**/*.md",),
        exclude=(),
        parser="markdown",
        flavor="plain",
        url_template="https://docs.example/{path}/",
        url_base_dir="docs",
        license=LicenseInfo(spdx="MIT", attribution="Demo", redistributable=True),
    )


def test_git_fetch_pins_and_sparse(upstream: Path, tmp_path: Path) -> None:
    spec = _spec(upstream)
    first = fetch_git(spec, tmp_path / "co", None)
    files = sorted(rel for rel, _ in first.iter_files(spec))
    assert files == ["docs/logs.md", "docs/ports.md"]
    assert not (tmp_path / "co" / "other").exists()  # sparse checkout
    new_sha = _commit(upstream, {"docs/new.md": "# New\n\ntext\n"}, "add")
    pinned = fetch_git(spec, tmp_path / "co", first.ref)  # stays on the pin
    assert pinned.ref == first.ref and not (tmp_path / "co" / "docs" / "new.md").exists()
    latest = fetch_git(spec, tmp_path / "co", None)
    assert latest.ref == new_sha
    with pytest.raises(FetchError):
        fetch_git(spec, tmp_path / "co", "not-a-sha")


def test_sparse_fetch_ignores_paths_invalid_on_windows(upstream: Path, tmp_path: Path) -> None:
    """Regression: systemd's repo has test files with ':' in their names. Outside the
    sparse cone they must not break the checkout on any OS (sparse index)."""
    blob = subprocess.run(
        ["git", "hash-object", "-w", "--stdin"],
        cwd=upstream,
        input="x\n",
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    _git(
        upstream,
        "-c",
        "core.protectNTFS=false",
        "update-index",
        "--add",
        "--cacheinfo",
        f"100644,{blob},other/id:000,sig:06.zst",
    )
    _git(upstream, "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-q", "-m", "bad path")
    spec = _spec(upstream)
    res = fetch_git(spec, tmp_path / "co", None)
    assert sorted(rel for rel, _ in res.iter_files(spec)) == ["docs/logs.md", "docs/ports.md"]


def _run(settings: Settings, spec: SourceSpec, emb, update: bool = False):
    return run_ingest(settings, [spec], {spec.id: spec}, update=update, embedder=emb)


def test_incremental_ingest(upstream: Path, tmp_path: Path, fake_embedder) -> None:
    settings = Settings.load(tmp_path / "home")
    spec = _spec(upstream)

    r1 = _run(settings, spec, fake_embedder)
    s1 = r1.sources[0]
    assert (s1.added, s1.changed, s1.removed) == (2, 0, 0)
    assert r1.embedded == r1.vectors > 0
    store = KnowledgeStore(settings.db_path)
    row = store.conn.execute(
        "SELECT d.url, c.text, c.commands_json, c.has_warning FROM chunks c "
        "JOIN documents d ON d.doc_id=c.doc_id WHERE c.text LIKE '%docker run%'"
    ).fetchone()
    assert row["url"] == "https://docs.example/ports/"
    assert "```console\n$ docker run -p 127.0.0.1:8080:80 nginx\n```" in row["text"]
    assert row["commands_json"] == '["docker run -p 127.0.0.1:8080:80 nginx"]'
    assert row["has_warning"] == 1
    store.close()

    # 1) unchanged source → nothing re-processed, nothing re-embedded
    calls = len(fake_embedder.embedded_texts)
    r2 = _run(settings, spec, fake_embedder)
    assert (r2.sources[0].unchanged, r2.embedded) == (2, 0)
    assert len(fake_embedder.embedded_texts) == calls

    # 2) upstream change: edit one page, delete one, add one → `update` moves the pin
    _commit(
        upstream,
        {
            "docs/logs.md": PAGE_B + "\nUse `--follow` to stream.\n",
            "docs/ports.md": None,
            "docs/new.md": "# New\n\nFresh page.\n",
        },
        "change",
    )
    r3 = _run(settings, spec, fake_embedder, update=True)
    s3 = r3.sources[0]
    assert (s3.added, s3.changed, s3.removed, s3.unchanged) == (1, 1, 1, 0)
    assert s3.previous_ref != s3.ref
    assert 0 < r3.embedded <= 2  # only new/changed text is embedded
    store = KnowledgeStore(settings.db_path)
    assert (
        store.conn.execute("SELECT COUNT(*) FROM chunks WHERE text LIKE '%docker run%'").fetchone()[
            0
        ]
        == 0
    )
    assert store.conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0] == r3.vectors
    store.close()
    idx = load_vector_index(settings.vectors_dir)
    assert idx is not None and len(idx.ids) == r3.vectors

    # 3) plain `ingest` after update stays on the new pin and is a no-op
    r4 = _run(settings, spec, fake_embedder)
    assert r4.sources[0].ref == s3.ref and r4.embedded == 0


def test_embedding_model_switch_requires_reindex(
    upstream: Path, tmp_path: Path, fake_embedder
) -> None:
    from tests.conftest import FakeEmbedder

    settings = Settings.load(tmp_path / "home")
    spec = _spec(upstream)
    _run(settings, spec, fake_embedder)
    with pytest.raises(RuntimeError, match="reindex"):
        _run(settings, spec, FakeEmbedder(key="other@model"))


def test_local_source_missing_paths_is_skipped(tmp_path: Path, fake_embedder) -> None:
    settings = Settings.load(tmp_path / "home")
    spec = replace(
        _spec(tmp_path),
        id="local-man",
        parser="man",
        local_only=True,
        fetch=FetchSpec(type="local", paths=(str(tmp_path / "does-not-exist"),)),
        include=("man1/*",),
    )
    r = _run(settings, spec, fake_embedder)
    assert r.sources[0].skipped
