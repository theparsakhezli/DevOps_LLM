from __future__ import annotations

import gzip
from pathlib import Path

from devopsllm.core.types import BlockKind
from devopsllm.ingestion.parsers.man import parse_man, read_man_text, unescape


def test_unescape() -> None:
    assert unescape(r"\fBss\fR \-lntp") == "ss -lntp"
    assert unescape(r"a\(em b") == "a— b"
    assert unescape(r"\e[0m") == "\\[0m"


def test_man7_page(fixtures_dir: Path) -> None:
    doc = parse_man((fixtures_dir / "man" / "portwho.8").read_text())
    assert doc.title == "portwho(8) — show which process owns a network port"
    defs = [b.text for b in doc.blocks if b.kind is BlockKind.DEFINITION]
    assert defs[0].startswith("-t, --tcp\n") and "Only consider TCP" in defs[0]
    assert defs[2].startswith("-n\n")
    code = [b.text for b in doc.blocks if b.kind is BlockKind.CODE]
    assert code == ["```\n$ sudo portwho -t 8080\nnginx  1234  root\n```"]
    headings = [b.text for b in doc.blocks if b.kind is BlockKind.HEADING]
    assert headings[:4] == ["Name", "Synopsis", "Description", "Options"]


def test_mdoc_page(fixtures_dir: Path) -> None:
    doc = parse_man((fixtures_dir / "man" / "tunnelctl.1").read_text())
    assert doc.title == "tunnelctl(1) — manage forwarding tunnels"
    texts = [b.text for b in doc.blocks]
    assert any(t.startswith("tunnelctl [-qv] [-L spec] destination") for t in texts)
    assert any("given as [user@]host or a URI." in t for t in texts)
    l_opt = next(t for t in texts if t.startswith("-L"))
    # two synopsis forms share one description; spacing-off regions render tightly
    assert l_opt.startswith("-L [bind_address:]port:host:hostport\n-L local_socket:host:hostport\n")
    assert "Forward a local port" in l_opt and "ssh(1)" in l_opt
    code = [b.text for b in doc.blocks if b.kind is BlockKind.CODE]
    assert code == ["```\n$ tunnelctl -L 5432:db.internal:5432 bastion\n```"]


def test_so_alias_page_is_empty() -> None:
    doc = parse_man('.\\" alias\n.so man8/iptables.8\n', fallback_name="iptables-legacy")
    assert doc.blocks == [] and doc.meta["alias_of"] == "man8/iptables.8"


def test_symlinked_man_pages_are_skipped(tmp_path: Path, fixtures_dir: Path) -> None:
    import os

    import pytest

    from devopsllm.core.types import LicenseInfo
    from devopsllm.ingestion.fetchers import FetchResult
    from devopsllm.ingestion.registry import FetchSpec, SourceSpec

    man8 = tmp_path / "man8"
    man8.mkdir()
    (man8 / "portwho.8").write_bytes((fixtures_dir / "man" / "portwho.8").read_bytes())
    try:
        os.symlink(man8 / "portwho.8", man8 / "pw.8")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this platform/user")
    spec = SourceSpec(
        id="local-man",
        name="m",
        homepage="",
        software="linux",
        category="c",
        version="local",
        fetch=FetchSpec(type="local", paths=(str(tmp_path),)),
        include=("man8/*",),
        exclude=(),
        parser="man",
        flavor="plain",
        url_template="",
        url_base_dir="",
        license=LicenseInfo(spdx="x", attribution="x", redistributable=False),
        local_only=True,
    )
    rels = [rel for rel, _ in FetchResult(roots=(tmp_path,), ref="t").iter_files(spec)]
    assert rels == ["man8/portwho.8"]


def test_gzip_man(tmp_path: Path, fixtures_dir: Path) -> None:
    raw = (fixtures_dir / "man" / "portwho.8").read_bytes()
    p = tmp_path / "portwho.8.gz"
    p.write_bytes(gzip.compress(raw))
    assert read_man_text(p) == raw.decode()
