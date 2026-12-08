"""Structure-aware chunker (docs/architecture/knowledge-model.md §4).

Rules:
  1. Split at section (heading) boundaries first, then by token budget.
  2. Never split code blocks, tables or admonitions. An oversized atomic block becomes its
     own chunk, prefixed with the paragraph that introduces it when that fits.
  3. Lists and long paragraphs may be split between items / lines.
  4. Tiny sections are appended to the previous chunk of the same document when they fit.
  5. Every chunk carries a deterministic context header (source › heading path) that is
     indexed but stored separately from the body.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass

from devopsllm.core.types import Block, BlockKind, Chunk, ChunkType, ParsedDocument

TokenCounter = Callable[[str], int]

SHELL_LANGS = {
    "",
    "sh",
    "bash",
    "shell",
    "console",
    "terminal",
    "zsh",
    "shell-session",
    "shellsession",
    "bash-session",
    "sh-session",
    "cli",
    "text",
    "none",
    "powershell",
}
PROMPT_RE = re.compile(r"^\s*(?:[\w.@-]+[:~\w/.-]*)?[$#%>]\s+(?=\S)")
DOLLAR_PROMPT_RE = re.compile(r"^\s*(?:[\w.@-]+[:~\w/.-]*)?\$\s+(?=\S)")
_KNOWN_CLI_HINT = re.compile(r"^(?:sudo\s+)?[a-z][\w.+-]*(?:\s|$)")


def approx_tokens(text: str) -> int:
    """Cheap tokenizer-free estimate (~1.3 tokens per whitespace word for technical text)."""
    return max(1, int(len(text.split()) * 1.3 + text.count("\n") * 0.2))


@dataclass
class ChunkerConfig:
    target_tokens: int = 350
    max_tokens: int = 600
    min_section_tokens: int = 40
    # Code blocks / tables are atomic up to this size; beyond it they are split at row or
    # top-level-line boundaries (knowledge-model.md §4). Keeps chunks within the embedder's
    # window and the LLM context budget.
    atomic_max_tokens: int = 1200


# ------------------------------------------------------------------------- commands


def _strip_fence(code: str) -> tuple[str, str]:
    """Return (info-string language, body) of a fenced block; tolerates leading lines such as
    a "(continued)" marker before the opening fence."""
    lines = code.split("\n")
    start = next(
        (i for i, ln in enumerate(lines[:3]) if ln.lstrip().startswith(("```", "~~~"))), None
    )
    if start is not None:
        lang = lines[start].strip().lstrip("`~").strip().split(" ")[0].lower()
        body = lines[start + 1 :]
        if body and body[-1].strip().startswith(("```", "~~~")):
            body = body[:-1]
        return lang, "\n".join(body)
    return "", code


_ALIGNED_GAP = re.compile(r"(?<=\S) {2,}(?=\S)")


def _looks_like_output(line: str) -> bool:
    """Heuristic for command *output* in blocks without prompts: tabular rows such as
    `my-pod   0/1   CrashLoopBackOff   200   2d9h` (column alignment = runs of spaces)."""
    return len(_ALIGNED_GAP.findall(line)) >= 2


def extract_commands(block: Block) -> list[str]:
    """Extract command lines from a shell-like code block.

    console/terminal blocks: prompt lines ($, #, %) are commands; the rest is output.
    sh/bash blocks: if any line has a `$ ` prompt, only those lines are commands (the
    rest is output); otherwise every non-comment line is. `#` starts a comment there.
    Backslash continuations are joined.
    """
    lang, body = _strip_fence(block.text)
    lang = block.lang or lang
    if lang not in SHELL_LANGS:
        return []
    lines = body.split("\n")
    console_like = lang in {
        "",
        "console",
        "terminal",
        "shell-session",
        "shellsession",
        "bash-session",
        "sh-session",
    }
    prompt_re = PROMPT_RE if console_like else DOLLAR_PROMPT_RE
    prompt_mode = any(prompt_re.match(ln) for ln in lines)
    cmds: list[str] = []
    buf = ""
    for ln in lines:
        if prompt_mode and not buf:
            m = prompt_re.match(ln)
            if not m:
                continue
            ln = ln[m.end() :]
        s = ln.strip()
        if not buf and (not s or s.startswith("#")):
            continue
        if s.endswith("\\"):
            buf += s[:-1].strip() + " "
            continue
        full = (buf + s).strip()
        buf = ""
        if not prompt_mode and console_like and _looks_like_output(full):
            continue  # prompt-less console/text block: skip column-aligned output rows
        if full and _KNOWN_CLI_HINT.match(full) and len(full) < 400:
            cmds.append(full)
    if buf.strip():
        cmds.append(buf.strip())
    return cmds


def command_argv0(cmd: str) -> str:
    try:
        parts = shlex.split(cmd, posix=True)
    except ValueError:
        parts = cmd.split()
    while parts and (
        parts[0] in {"sudo", "doas", "env", "time", "nohup", "exec"} or "=" in parts[0]
    ):
        parts = parts[1:]
    return parts[0].rsplit("/", 1)[-1] if parts else ""


# ------------------------------------------------------------------------- classification

_TROUBLE = re.compile(
    r"troubleshoot|debug|diagnos|common (?:issues|errors|problems)|faq|known issues", re.I
)


def classify_chunk(
    heading_path: list[str], blocks: list[Block], doc_path: str, is_man: bool, man_section: str
) -> ChunkType:
    hp = " / ".join(heading_path).lower()
    path = doc_path.lower()
    n_code = sum(1 for b in blocks if b.kind is BlockKind.CODE)
    n_def = sum(1 for b in blocks if b.kind is BlockKind.DEFINITION)
    has_ordered = any(b.kind is BlockKind.LIST and b.level == 1 for b in blocks)
    if _TROUBLE.search(hp) or "/debug" in path or "troubleshoot" in path:
        return ChunkType.TROUBLESHOOTING
    if is_man:
        if "example" in hp:
            return ChunkType.EXAMPLE
        if man_section.startswith("5"):
            return ChunkType.CONFIG_REFERENCE
        return (
            ChunkType.COMMAND_REFERENCE
            if n_def or "option" in hp or "synopsis" in hp
            else ChunkType.PROSE
        )
    if "/reference/" in path or "/cli/" in path:
        if re.search(r"config|settings|options", hp + path):
            return ChunkType.CONFIG_REFERENCE
        return ChunkType.COMMAND_REFERENCE
    if has_ordered and n_code:
        return ChunkType.PROCEDURE
    if n_code and n_code >= max(1, len(blocks) // 2):
        return ChunkType.EXAMPLE
    if "/concepts/" in path or "overview" in hp:
        return ChunkType.CONCEPT
    return ChunkType.PROSE


# ------------------------------------------------------------------------- chunking


def _split_large(block: Block, max_tokens: int, count: TokenCounter) -> list[Block]:
    """Split a non-atomic block (list / paragraph / definition) into pieces ≤ max_tokens."""
    if block.kind is BlockKind.LIST:
        units = re.split(r"\n(?=\s{0,3}(?:[-*+]|\d+[.)])\s)", block.text)
    else:
        units = re.split(r"(?<=[.!?])\s+(?=[A-Z])|\n", block.text)
    pieces: list[Block] = []
    cur: list[str] = []
    for u in units:
        cand = "\n".join([*cur, u]) if block.kind is BlockKind.LIST else " ".join([*cur, u])
        if cur and count(cand) > max_tokens:
            sep = "\n" if block.kind is BlockKind.LIST else " "
            pieces.append(Block(block.kind, sep.join(cur), level=block.level))
            cur = [u]
        else:
            cur.append(u)
    if cur:
        sep = "\n" if block.kind is BlockKind.LIST else " "
        pieces.append(Block(block.kind, sep.join(cur), level=block.level))
    return pieces


CONTINUED = "(continued)"


def _pack_lines(
    lines: list[str], limit: int, count: TokenCounter, prefer_split: re.Pattern[str] | None = None
) -> list[list[str]]:
    """Group lines into pieces ≤ limit tokens, preferring to break *before* lines that match
    `prefer_split` (e.g. top-level YAML keys) once a piece is at least half full."""
    pieces: list[list[str]] = []
    cur: list[str] = []
    cur_tok = 0
    for ln in lines:
        t = count(ln) if ln.strip() else 1
        boundary = prefer_split is not None and prefer_split.match(ln) is not None
        if cur and (cur_tok + t > limit or (boundary and cur_tok >= limit // 2)):
            pieces.append(cur)
            cur, cur_tok = [], 0
        cur.append(ln)
        cur_tok += t
    if cur:
        pieces.append(cur)
    return pieces


_TOP_LEVEL = re.compile(r"^(?:\S|$)")  # unindented line or blank line


def split_oversized_atomic(block: Block, limit: int, count: TokenCounter) -> list[Block]:
    """The only exception to "never split atomic blocks" (knowledge-model.md §4): reference
    tables and whole sample config files can be many thousands of tokens. Tables are split
    between rows with the header repeated; code is split at top-level lines and re-fenced
    with the same info string. Every piece after the first is marked as a continuation."""
    if count(block.text) <= limit:
        return [block]
    if block.kind is BlockKind.TABLE:
        rows = block.text.split("\n")
        header, body = rows[:2], rows[2:]
        parts = _pack_lines(body, limit - count("\n".join(header)), count)
        return [
            Block(BlockKind.TABLE, "\n".join(([] if i == 0 else [CONTINUED]) + header + p))
            for i, p in enumerate(parts)
        ]
    if block.kind is BlockKind.CODE:
        lines = block.text.split("\n")
        if len(lines) >= 2 and lines[0].lstrip().startswith(("```", "~~~")):
            opening, closing, body = lines[0], lines[-1], lines[1:-1]
        else:
            opening, closing, body = "```", "```", lines
        parts = _pack_lines(body, limit, count, prefer_split=_TOP_LEVEL)
        out = []
        for i, p in enumerate(parts):
            text = "\n".join([opening, *p, closing])
            if i:
                text = f"{CONTINUED}\n\n{text}"
            out.append(Block(BlockKind.CODE, text, lang=block.lang))
        return out
    return [block]


def chunk_document(
    doc: ParsedDocument,
    *,
    doc_id: str,
    doc_path: str,
    source_name: str,
    software: str,
    version: str,
    is_man: bool = False,
    count: TokenCounter = approx_tokens,
    cfg: ChunkerConfig | None = None,
) -> list[Chunk]:
    cfg = cfg or ChunkerConfig()
    title = doc.title.strip() or doc_path

    # 1) sections: (heading path, blocks)
    sections: list[tuple[list[str], list[Block]]] = []
    stack: list[tuple[int, str]] = []
    cur_blocks: list[Block] = []

    def path_now() -> list[str]:
        hp = [title]
        for _, h in stack:
            if h and h != title:
                hp.append(h)
        return hp

    for b in doc.blocks:
        if b.kind is BlockKind.HEADING:
            if cur_blocks:
                sections.append((path_now(), cur_blocks))
                cur_blocks = []
            if b.level <= 1 and b.text.strip() == title:
                stack = []
                continue
            while stack and stack[-1][0] >= b.level:
                stack.pop()
            stack.append((b.level, b.text.strip()))
            continue
        cur_blocks.append(b)
    if cur_blocks:
        sections.append((path_now(), cur_blocks))

    # 2) pack blocks into chunks
    raw_chunks: list[tuple[list[str], list[Block]]] = []
    for hp, blocks in sections:
        expanded: list[Block] = []
        for b in blocks:
            if not b.is_atomic and count(b.text) > cfg.max_tokens:
                expanded.extend(_split_large(b, cfg.max_tokens, count))
            elif b.is_atomic and count(b.text) > cfg.atomic_max_tokens:
                expanded.extend(split_oversized_atomic(b, cfg.atomic_max_tokens, count))
            else:
                expanded.append(b)
        section_tokens = sum(count(b.text) for b in expanded)
        # rule 4: tiny section → append to previous chunk when it fits
        if (
            raw_chunks
            and section_tokens < cfg.min_section_tokens
            and sum(count(x.text) for x in raw_chunks[-1][1]) + section_tokens <= cfg.max_tokens
        ):
            heading = Block(BlockKind.PARAGRAPH, f"**{hp[-1]}**") if len(hp) > 1 else None
            raw_chunks[-1][1].extend(([heading] if heading else []) + expanded)
            continue
        buf: list[Block] = []
        buf_tokens = 0
        for b in expanded:
            t = count(b.text)
            if (
                buf
                and buf_tokens + t > cfg.target_tokens
                and (buf_tokens + t > cfg.max_tokens or buf_tokens >= cfg.target_tokens * 0.6)
            ):
                # keep an introducing paragraph together with the code it introduces
                carry: list[Block] = []
                if (
                    b.kind is BlockKind.CODE
                    and buf[-1].kind is BlockKind.PARAGRAPH
                    and len(buf) > 1
                ) and count(buf[-1].text) + t <= cfg.max_tokens:
                    carry = [buf.pop()]
                raw_chunks.append((hp, buf))
                buf = carry
                buf_tokens = sum(count(x.text) for x in buf)
            buf.append(b)
            buf_tokens += t
        if buf:
            raw_chunks.append((hp, buf))

    # 3) materialise
    chunks: list[Chunk] = []
    man_section = doc.meta.get("man_section", "")
    ver = f" ({software} {version})" if version and version != "latest" else f" ({software})"
    for ordinal, (hp, blocks) in enumerate(raw_chunks):
        text = "\n\n".join(b.text for b in blocks).strip()
        if not text:
            continue
        commands: list[str] = []
        langs: list[str] = []
        for b in blocks:
            if b.kind is BlockKind.CODE:
                lang = b.lang or _strip_fence(b.text)[0]
                if lang and lang not in langs:
                    langs.append(lang)
                commands.extend(c for c in extract_commands(b) if c not in commands)
        has_warning = any(
            b.kind is BlockKind.ADMONITION
            and b.admonition in {"warning", "caution", "danger", "important"}
            for b in blocks
        ) or bool(re.search(r"\b(?:warning|caution|danger)\b:", text, re.I))
        requires_root = bool(
            re.search(r"(?:^|\s|`)sudo\s|\bas root\b|\broot privileges\b", text, re.I)
        )
        header = f"{source_name} › {' › '.join(hp)}{ver}"
        chunks.append(
            Chunk(
                chunk_id=f"{doc_id}#{ordinal}",
                doc_id=doc_id,
                ordinal=ordinal,
                heading_path=hp,
                context_header=header,
                text=text,
                chunk_type=classify_chunk(hp, blocks, doc_path, is_man, man_section),
                commands=commands,
                code_langs=langs,
                has_warning=has_warning,
                requires_root=requires_root,
                token_count=count(header + "\n\n" + text),
            )
        )
    # re-number ordinals densely (empty chunks were skipped)
    for i, c in enumerate(chunks):
        c.ordinal = i
        c.chunk_id = f"{doc_id}#{i}"
    return chunks
