"""Source registry: declarative TOML recipes in knowledge/sources/*.toml.

A recipe says *where* to fetch a source, *which* files to read, *how* to parse them,
and under *which licence* the content is used. The repository ships recipes, never
third-party content (ADR-009).
"""

from __future__ import annotations

import contextlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from devopsllm.core.types import LicenseInfo

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
FETCH_TYPES = {"git", "local"}
PARSERS = {"markdown", "man", "docbook", "nginx-xml"}
MARKDOWN_FLAVORS = {"plain", "hugo", "docusaurus", "tldr", "mkdocs"}


class RegistryError(ValueError):
    pass


@dataclass(frozen=True)
class FetchSpec:
    type: str
    url: str = ""  # git: https URL
    branch: str = "main"
    sparse: tuple[str, ...] = ()  # git sparse-checkout directories
    paths: tuple[str, ...] = ()  # local: absolute directories to read


@dataclass(frozen=True)
class SourceSpec:
    id: str
    name: str
    homepage: str
    software: str
    category: str
    version: str
    fetch: FetchSpec
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    parser: str
    flavor: str
    url_template: str
    url_base_dir: str
    license: LicenseInfo
    priority: int = 50
    local_only: bool = False
    options: dict[str, Any] = field(default_factory=dict)

    def matches(self, rel_path: str) -> bool:
        return any(glob_match(rel_path, g) for g in self.include) and not any(
            glob_match(rel_path, g) for g in self.exclude
        )

    def url_for(self, rel_path: str, meta: dict[str, str] | None = None) -> str:
        """Map a repo-relative file path to its canonical public URL (never invented:
        derived only from the recipe's template). Templates may use {path}, {name}, {file},
        {rel} and document metadata such as {id}; if a referenced key is missing the URL is
        left empty rather than guessed."""
        if not self.url_template:
            return ""
        p = PurePosixPath(rel_path)
        if self.url_base_dir:
            with contextlib.suppress(ValueError):
                p = p.relative_to(self.url_base_dir)
        stem = p.with_suffix("") if p.suffix in {".md", ".mdx"} else p
        parts = list(stem.parts)
        if parts and parts[-1] in {"_index", "index", "README"}:
            parts = parts[:-1]
        path = "/".join(parts)
        fields = {**(meta or {}), "path": path, "name": p.stem, "file": p.name, "rel": rel_path}
        try:
            return self.url_template.format(**fields)
        except (KeyError, IndexError):
            return ""


# --------------------------------------------------------------------------- glob


_GLOB_CACHE: dict[str, re.Pattern[str]] = {}


def glob_match(path: str, pattern: str) -> bool:
    """Match a posix relative path against a glob supporting **, * and ?."""
    rx = _GLOB_CACHE.get(pattern)
    if rx is None:
        out = []
        i = 0
        while i < len(pattern):
            c = pattern[i]
            if pattern.startswith("**/", i):
                out.append("(?:.*/)?")
                i += 3
                continue
            if pattern.startswith("**", i):
                out.append(".*")
                i += 2
                continue
            if c == "*":
                out.append("[^/]*")
            elif c == "?":
                out.append("[^/]")
            else:
                out.append(re.escape(c))
            i += 1
        rx = re.compile("^" + "".join(out) + "$")
        _GLOB_CACHE[pattern] = rx
    return rx.match(path) is not None


# --------------------------------------------------------------------------- loading


def _req(d: dict[str, Any], key: str, where: str) -> Any:
    if key not in d:
        raise RegistryError(f"{where}: missing required key '{key}'")
    return d[key]


def parse_source(data: dict[str, Any], where: str = "<memory>") -> SourceSpec:
    sid = _req(data, "id", where)
    if not isinstance(sid, str) or not _ID_RE.match(sid):
        raise RegistryError(f"{where}: invalid id {sid!r}")
    fetch_d = _req(data, "fetch", where)
    ftype = _req(fetch_d, "type", where)
    if ftype not in FETCH_TYPES:
        raise RegistryError(f"{where}: unsupported fetch.type {ftype!r}")
    url = fetch_d.get("url", "")
    if ftype == "git" and not str(url).startswith("https://"):
        raise RegistryError(f"{where}: git sources must use an https:// URL")
    branch = str(fetch_d.get("branch", "main"))
    if not re.fullmatch(r"[A-Za-z0-9._/-]+", branch) or branch.startswith("-"):
        raise RegistryError(f"{where}: invalid branch {branch!r}")
    fetch = FetchSpec(
        type=ftype,
        url=url,
        branch=branch,
        sparse=tuple(fetch_d.get("sparse", ())),
        paths=tuple(fetch_d.get("paths", ())),
    )
    lic_d = _req(data, "license", where)
    lic = LicenseInfo(
        spdx=str(_req(lic_d, "spdx", where)),
        attribution=str(_req(lic_d, "attribution", where)),
        redistributable=bool(_req(lic_d, "redistributable", where)),
        share_alike=bool(lic_d.get("share_alike", False)),
        commercial_use=bool(lic_d.get("commercial_use", True)),
        derivatives_allowed=bool(lic_d.get("derivatives_allowed", True)),
        review_status=str(lic_d.get("review_status", "unreviewed")),
    )
    parser = _req(data, "parser", where)
    if parser not in PARSERS:
        raise RegistryError(f"{where}: unsupported parser {parser!r}")
    flavor = data.get("flavor", "plain")
    if parser == "markdown" and flavor not in MARKDOWN_FLAVORS:
        raise RegistryError(f"{where}: unsupported markdown flavor {flavor!r}")
    url_d = data.get("url", {})
    return SourceSpec(
        id=sid,
        name=_req(data, "name", where),
        homepage=data.get("homepage", ""),
        software=_req(data, "software", where),
        category=_req(data, "category", where),
        version=str(data.get("version", "latest")),
        fetch=fetch,
        include=tuple(_req(data, "include", where)),
        exclude=tuple(data.get("exclude", ())),
        parser=parser,
        flavor=flavor,
        url_template=url_d.get("template", ""),
        url_base_dir=url_d.get("base_dir", ""),
        license=lic,
        priority=int(data.get("priority", 50)),
        local_only=bool(data.get("local_only", False)),
        options=dict(data.get("options", {})),
    )


def load_registry(dirs: list[Path]) -> dict[str, SourceSpec]:
    specs: dict[str, SourceSpec] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.toml")):
            with f.open("rb") as fh:
                spec = parse_source(tomllib.load(fh), where=str(f))
            if spec.id in specs:
                raise RegistryError(f"{f}: duplicate source id {spec.id!r}")
            specs[spec.id] = spec
    return specs
