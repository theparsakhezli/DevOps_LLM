from __future__ import annotations

import pytest

from devopsllm.core.config import builtin_sources_dir
from devopsllm.ingestion.registry import RegistryError, glob_match, load_registry, parse_source


def _base(**over):
    d = {
        "id": "demo-docs",
        "name": "Demo",
        "software": "demo",
        "category": "misc",
        "parser": "markdown",
        "include": ["docs/**/*.md"],
        "fetch": {"type": "git", "url": "https://example.org/demo.git"},
        "license": {"spdx": "MIT", "attribution": "Demo authors", "redistributable": True},
    }
    d.update(over)
    return d


@pytest.mark.parametrize(
    ("path", "pattern", "ok"),
    [
        ("docs/a.md", "docs/**/*.md", True),
        ("docs/x/y/a.md", "docs/**/*.md", True),
        ("docs/a.txt", "docs/**/*.md", False),
        ("other/a.md", "docs/**/*.md", False),
        ("ssh.1", "*.1", True),
        ("sub/ssh.1", "*.1", False),
        ("man8/ss.8.gz", "man8/*", True),
        (
            "content/en/docs/reference/glossary/pod.md",
            "content/en/docs/reference/glossary/**",
            True,
        ),
    ],
)
def test_glob_match(path: str, pattern: str, ok: bool) -> None:
    assert glob_match(path, pattern) is ok


def test_rejects_non_https_git() -> None:
    with pytest.raises(RegistryError, match="https"):
        parse_source(_base(fetch={"type": "git", "url": "http://example.org/x.git"}))


@pytest.mark.parametrize("bad_id", ["Demo", "-x", "a", "has space", "x" * 80])
def test_rejects_bad_ids(bad_id: str) -> None:
    with pytest.raises(RegistryError):
        parse_source(_base(id=bad_id))


def test_rejects_option_like_branch() -> None:
    with pytest.raises(RegistryError, match="branch"):
        parse_source(
            _base(fetch={"type": "git", "url": "https://e.org/x.git", "branch": "--upload-pack=x"})
        )


def test_requires_license() -> None:
    d = _base()
    del d["license"]
    with pytest.raises(RegistryError, match="license"):
        parse_source(d)


def test_url_mapping() -> None:
    spec = parse_source(
        _base(url={"base_dir": "content/manuals", "template": "https://docs.example/{path}/"})
    )
    assert (
        spec.url_for("content/manuals/engine/network/_index.md")
        == "https://docs.example/engine/network/"
    )
    assert spec.url_for("content/manuals/engine/network/drivers/bridge.md") == (
        "https://docs.example/engine/network/drivers/bridge/"
    )
    tl = parse_source(_base(url={"template": "https://github.com/t/t/blob/main/{rel}"}))
    assert tl.url_for("pages/linux/ss.md") == "https://github.com/t/t/blob/main/pages/linux/ss.md"
    assert parse_source(_base()).url_for("docs/a.md") == ""  # never invent a URL
    pg = parse_source(_base(url={"template": "https://pg.example/docs/{id}.html"}))
    assert pg.url_for("x.sgml", {"id": "client-authentication"}) == (
        "https://pg.example/docs/client-authentication.html"
    )
    assert pg.url_for("x.sgml") == ""  # missing metadata → no URL, not a guess


def test_builtin_registry_loads_and_is_license_complete() -> None:
    reg = load_registry([builtin_sources_dir()])
    assert {"tldr-pages", "docker-docs", "kubernetes-docs", "openssh-man", "local-man"} <= set(reg)
    for spec in reg.values():
        assert spec.license.spdx and spec.license.attribution
        if spec.local_only:
            assert spec.license.redistributable is False
