"""Component versions reported by `devopsllm version`."""

from __future__ import annotations

from devopsllm.ingestion.parsers import PARSER_VERSION
from devopsllm.store.db import SCHEMA_VERSION


def versions() -> dict[str, str]:
    return {"parser": PARSER_VERSION, "store_schema": str(SCHEMA_VERSION)}
