"""Pinned local LLMs (ADR-004).

Policy: official publisher repos only (model vendor or ggml-org, the llama.cpp maintainers);
Apache-2.0/MIT licences only; every file pinned by repository revision AND sha256.
Choices are provisional until DevOpsBench answer benchmarks (Phase 3).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GGUFModelSpec:
    id: str
    repo: str
    revision: str
    file: str
    sha256: str
    size_bytes: int
    params: str
    license_spdx: str
    context: int  # context window we run it with (not the model maximum)
    profile: str  # tiny | small | medium
    notes: str = ""


LLM_MODELS: dict[str, GGUFModelSpec] = {
    "granite-4.1-3b": GGUFModelSpec(
        id="granite-4.1-3b",
        repo="ibm-granite/granite-4.1-3b-GGUF",
        revision="ab4701481089b58a082ef63cc1cee738887293ff",
        file="granite-4.1-3b-Q4_K_M.gguf",
        sha256="662b0626cd58f443baea23559b469df6576a81d349649c59413b36a9fb32eb29",
        size_bytes=2_099_501_664,
        params="3B",
        license_spdx="Apache-2.0",
        context=4096,
        profile="small",
        notes="IBM official GGUF; no thinking mode (fast answers). Default.",
    ),
    "qwen3.5-0.8b": GGUFModelSpec(
        id="qwen3.5-0.8b",
        repo="ggml-org/Qwen3.5-0.8B-GGUF",
        revision="1c0b5292de5ccd62235595d1557c0d70d46c3d9d",
        file="Qwen3.5-0.8B-Q8_0.gguf",
        sha256="49738991d8d1441056f9048043a518bf61ff8c83bb51eed9b621358f7797da30",
        size_bytes=833_590_240,
        params="0.8B",
        license_spdx="Apache-2.0",
        context=4096,
        profile="tiny",
        notes="Ultra-light option for 4 GB machines; weaker reasoning.",
    ),
}

DEFAULT_LLM = "granite-4.1-3b"
