"""Fetchers: obtain a source's files locally and report the exact revision.

Only two mechanisms in Phase 1, both preferred by ADR-009:
  * git   — blobless, shallow, sparse checkout of an https repository, pinned by commit
  * local — files already on this machine (e.g. /usr/share/man); never redistributed

There is deliberately no generic HTTP crawler yet.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from devopsllm.core.config import is_offline
from devopsllm.ingestion.registry import SourceSpec

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


class FetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class FetchResult:
    roots: tuple[Path, ...]
    ref: str  # git commit sha, or a digest of the local file listing

    def iter_files(self, spec: SourceSpec) -> Iterator[tuple[str, Path]]:
        """Yield (relative posix path, absolute path) for files the recipe includes."""
        for root in self.roots:
            if not root.is_dir():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = sorted(d for d in dirnames if d != ".git")
                for fn in sorted(filenames):
                    abs_p = Path(dirpath) / fn
                    if abs_p.is_symlink():
                        # fetched repos: never follow symlinks (could point outside).
                        # local man trees: symlinks are aliases (addgroup -> adduser) of
                        # pages that are indexed under their real name anyway.
                        continue
                    rel = abs_p.relative_to(root).as_posix()
                    if spec.matches(rel):
                        yield rel, abs_p


def _git(args: list[str], cwd: Path | None = None, timeout: int = 1800) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "echo"}
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as e:
        raise FetchError("git is not installed or not on PATH") from e
    except subprocess.TimeoutExpired as e:
        raise FetchError(f"git {args[0]} timed out") from e
    if proc.returncode != 0:
        raise FetchError(f"git {' '.join(args[:2])} failed: {proc.stderr.strip()[:500]}")
    return proc.stdout.strip()


def _sparse(checkout: Path, dirs: tuple[str, ...]) -> None:
    # --sparse-index keeps paths outside the cone out of the index entirely. Without it,
    # Git for Windows rejects the whole checkout when *any* path in the tree is invalid on
    # NTFS (e.g. systemd's test files contain ':'), even though it would never be written.
    _git(["sparse-checkout", "set", "--cone", "--sparse-index", "--", *dirs], cwd=checkout)


def fetch_git(spec: SourceSpec, checkout: Path, ref: str | None) -> FetchResult:
    """Fetch `ref` (a pinned sha) or, when None, the tip of the recipe's branch."""
    target = ref or spec.fetch.branch
    if ref is not None and not _SHA_RE.match(ref):
        raise FetchError(f"pinned ref for {spec.id} is not a full commit sha: {ref!r}")
    if not (checkout / ".git").is_dir():
        if is_offline():
            raise FetchError(f"{spec.id}: no local checkout and DEVOPSLLM_OFFLINE is set")
        checkout.mkdir(parents=True, exist_ok=True)
        _git(["init", "-q"], cwd=checkout)
        _git(["remote", "add", "origin", spec.fetch.url], cwd=checkout)
        _git(["config", "remote.origin.promisor", "true"], cwd=checkout)
        _git(["config", "remote.origin.partialclonefilter", "blob:none"], cwd=checkout)
        _git(["config", "core.autocrlf", "false"], cwd=checkout)
        if spec.fetch.sparse:
            _sparse(checkout, spec.fetch.sparse)
    elif spec.fetch.sparse:
        _sparse(checkout, spec.fetch.sparse)

    have_target = False
    if ref is not None:
        try:
            have_target = (
                _git(["rev-parse", "--verify", "-q", f"{ref}^{{commit}}"], cwd=checkout) == ref
            )
        except FetchError:
            have_target = False
    if not have_target:
        if is_offline():
            raise FetchError(f"{spec.id}: revision {target} not available offline")
        _git(
            ["fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", "--", target],
            cwd=checkout,
        )
        target = "FETCH_HEAD"
    _git(["checkout", "-q", "--detach", "-f", target], cwd=checkout)
    sha = _git(["rev-parse", "HEAD"], cwd=checkout)
    return FetchResult(roots=(checkout,), ref=sha)


def fetch_local(spec: SourceSpec) -> FetchResult:
    roots = tuple(Path(p).expanduser() for p in spec.fetch.paths)
    h = hashlib.sha256()
    probe = FetchResult(roots=roots, ref="")
    for rel, abs_p in probe.iter_files(spec):
        st = abs_p.stat()
        h.update(f"{rel}\0{st.st_size}\0{int(st.st_mtime)}\n".encode())
    return FetchResult(roots=roots, ref="local-" + h.hexdigest()[:16])


def fetch(spec: SourceSpec, checkouts_dir: Path, ref: str | None) -> FetchResult:
    if spec.fetch.type == "git":
        return fetch_git(spec, checkouts_dir / spec.id, ref)
    if spec.fetch.type == "local":
        return fetch_local(spec)
    raise FetchError(f"unsupported fetch type {spec.fetch.type}")
