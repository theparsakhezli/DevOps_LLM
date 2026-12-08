"""Download and verify local GGUF model files."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from devopsllm.core.config import is_offline
from devopsllm.llm.catalog import GGUFModelSpec


class ModelUnavailable(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def local_path(spec: GGUFModelSpec, models_dir: Path) -> Path:
    return models_dir / "gguf" / spec.id / spec.file


def ensure_model(spec: GGUFModelSpec, models_dir: Path, download: bool = True) -> Path:
    """Return the verified local path of a model, downloading it once if allowed.

    A verified marker (`.sha256-ok`) avoids re-hashing multi-GB files on every start; the
    marker records size and mtime, so a modified file is re-verified."""
    path = local_path(spec, models_dir)
    marker = path.with_suffix(".sha256-ok")
    if path.exists():
        st = path.stat()
        stamp = f"{spec.sha256} {st.st_size} {int(st.st_mtime)}"
        if marker.exists() and marker.read_text(encoding="utf-8") == stamp:
            return path
        if _sha256(path) == spec.sha256:
            marker.write_text(stamp, encoding="utf-8")
            return path
        raise ModelUnavailable(f"{path} does not match the pinned sha256; delete it and retry")
    if not download or is_offline():
        raise ModelUnavailable(
            f"model {spec.id} is not downloaded (run `devopsllm model pull {spec.id}`)"
        )
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from huggingface_hub import hf_hub_download

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(
        hf_hub_download(
            repo_id=spec.repo,
            filename=spec.file,
            revision=spec.revision,
            local_dir=str(path.parent / ".download"),
        )
    )
    if _sha256(tmp) != spec.sha256:
        tmp.unlink(missing_ok=True)
        raise ModelUnavailable(f"{spec.repo}/{spec.file}: sha256 mismatch, download discarded")
    tmp.replace(path)
    st = path.stat()
    marker.write_text(f"{spec.sha256} {st.st_size} {int(st.st_mtime)}", encoding="utf-8")
    return path
