"""Core domain types shared by ingestion, storage and retrieval.

See docs/architecture/knowledge-model.md for the rationale behind each field.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import StrEnum


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- licence


@dataclass(frozen=True)
class LicenseInfo:
    spdx: str
    attribution: str
    redistributable: bool
    share_alike: bool = False
    commercial_use: bool = True
    derivatives_allowed: bool = True
    review_status: str = "unreviewed"  # unreviewed | approved | needs-legal


# --------------------------------------------------------------------------- normalised AST


class BlockKind(StrEnum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    CODE = "code"
    LIST = "list"
    TABLE = "table"
    ADMONITION = "admonition"
    DEFINITION = "definition"  # term + description (man OPTIONS, .TP / .It)


@dataclass
class Block:
    kind: BlockKind
    text: str
    level: int = 0  # heading level (1..6); 0 otherwise
    lang: str = ""  # code language
    admonition: str = ""  # note | warning | caution | danger | tip …

    @property
    def is_atomic(self) -> bool:
        """Atomic blocks are never split by the chunker."""
        return self.kind in (BlockKind.CODE, BlockKind.TABLE, BlockKind.ADMONITION)


@dataclass
class ParsedDocument:
    """Output of every parser: a flat block list in document order."""

    title: str
    blocks: list[Block]
    meta: dict[str, str] = field(default_factory=dict)


# --------------------------------------------------------------------------- chunks


class ChunkType(StrEnum):
    PROSE = "prose"
    PROCEDURE = "procedure"
    COMMAND_REFERENCE = "command-reference"
    CONFIG_REFERENCE = "config-reference"
    EXAMPLE = "example"
    TROUBLESHOOTING = "troubleshooting"
    CONCEPT = "concept"


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    ordinal: int
    heading_path: list[str]
    context_header: str
    text: str
    chunk_type: ChunkType
    commands: list[str]
    code_langs: list[str]
    has_warning: bool
    requires_root: bool
    token_count: int

    @property
    def content_hash(self) -> str:
        return sha256_text(self.text)

    @property
    def index_text(self) -> str:
        """Text that is embedded and BM25-indexed: header + body."""
        return f"{self.context_header}\n\n{self.text}"


@dataclass
class DocumentRecord:
    doc_id: str
    source_id: str
    path: str
    title: str
    url: str
    software: str
    version: str
    category: str
    content_hash: str
    meta: dict[str, str] = field(default_factory=dict)
