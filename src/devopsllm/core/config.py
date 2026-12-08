"""Runtime configuration: paths and environment overrides.

Environment variables:
  DEVOPSLLM_HOME     data directory (knowledge base, models, source checkouts)
  DEVOPSLLM_OFFLINE  "1" forbids any network access by our process
  DEVOPSLLM_SOURCES  extra directory of source registry *.toml files
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


def _default_home() -> Path:
    if env := os.environ.get("DEVOPSLLM_HOME"):
        return Path(env).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "devopsllm"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "devopsllm"


def is_offline() -> bool:
    return os.environ.get("DEVOPSLLM_OFFLINE", "").strip().lower() in {"1", "true", "yes"}


def builtin_sources_dir() -> Path:
    """Registry shipped with the package (repo checkout: knowledge/sources)."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "knowledge" / "sources"
        if cand.is_dir():
            return cand
    return here.parent.parent / "knowledge_sources"  # wheel layout (future)


@dataclass(frozen=True)
class Settings:
    home: Path

    @property
    def db_path(self) -> Path:
        return self.home / "knowledge" / "knowledge.db"

    @property
    def vectors_dir(self) -> Path:
        return self.home / "knowledge"

    @property
    def lock_path(self) -> Path:
        return self.home / "knowledge" / "knowledge.lock"

    @property
    def checkouts_dir(self) -> Path:
        return self.home / "sources"

    @property
    def models_dir(self) -> Path:
        return self.home / "models"

    @property
    def source_dirs(self) -> list[Path]:
        dirs = [builtin_sources_dir()]
        if extra := os.environ.get("DEVOPSLLM_SOURCES"):
            dirs.append(Path(extra).expanduser())
        return dirs

    @classmethod
    def load(cls, home: Path | None = None) -> Settings:
        return cls(home=(home or _default_home()).resolve())
