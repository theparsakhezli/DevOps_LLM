"""Markdown parser (CommonMark + GFM tables) with flavor-specific pre-cleaning.

Design: markdown-it-py gives us block boundaries (`token.map` line ranges); we slice the
*original source lines* for each top-level block. Code blocks, tables and lists are
therefore preserved byte-for-byte (minus front matter / shortcodes), which is what an
LLM needs to quote commands accurately.

Static parsing only: Hugo/Docusaurus build tooling is never executed.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from markdown_it import MarkdownIt

from devopsllm.core.types import Block, BlockKind, ParsedDocument

_MD = MarkdownIt("commonmark", {"html": True}).enable("table")

# Callable that resolves an include/code-sample path to text (or None).
Resolver = Callable[[str], str | None]

_ADMONITION_WORDS = ("note", "tip", "important", "warning", "caution", "danger")


# --------------------------------------------------------------------------- front matter


def split_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Return (scalar front-matter keys, body). Supports YAML (---) and TOML (+++)."""
    meta: dict[str, str] = {}
    for fence, sep in (("---", ":"), ("+++", "=")):
        if text.startswith(fence + "\n") or text.startswith(fence + "\r\n"):
            end = re.search(rf"^{re.escape(fence)}\s*$", text[len(fence) + 1 :], re.M)
            if not end:
                return meta, text
            raw = text[len(fence) + 1 : len(fence) + 1 + end.start()]
            body = text[len(fence) + 1 + end.end() :]
            for line in raw.splitlines():
                m = re.match(rf"^([A-Za-z_][\w-]*)\s*{re.escape(sep)}\s*(.+?)\s*$", line)
                if m and not line.startswith((" ", "\t")):
                    val = m.group(2).strip()
                    if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                        val = val[1:-1]
                    meta[m.group(1)] = val
            return meta, body.lstrip("\r\n")
    return meta, text


# --------------------------------------------------------------------------- flavor cleaners

_SC_ARG = r'(?:\s+(?:[\w-]+=)?(?:"[^"]*"|\'[^\']*\'|[^\s%>]+))*'
_HUGO_ANY = re.compile(r"\{\{[<%]\s*/?\s*[\w./-]+" + _SC_ARG + r"\s*/?\s*[>%]\}\}")


def _sc_attr(tag: str, name: str) -> str | None:
    m = re.search(rf'\b{name}\s*=\s*"([^"]*)"', tag) or re.search(rf"\b{name}\s*=\s*'([^']*)'", tag)
    return m.group(1) if m else None


def _sc_first_positional(tag: str) -> str | None:
    m = re.match(r'\{\{[<%]\s*[\w./-]+\s+"([^"]*)"', tag) or re.match(
        r"\{\{[<%]\s*[\w./-]+\s+([^\s\"'=%>]+)", tag
    )
    return m.group(1) if m else None


def clean_hugo(
    body: str,
    params: dict[str, str] | None = None,
    resolve: Resolver | None = None,
) -> str:
    """Rewrite the Hugo shortcodes used by docs.docker.com / kubernetes.io into plain
    Markdown. Unknown shortcodes are removed but their inner content is kept."""
    params = params or {}

    def repl(m: re.Match[str]) -> str:
        tag = m.group(0)
        name_m = re.match(r"\{\{[<%]\s*(/?)\s*([\w./-]+)", tag)
        if not name_m:
            return ""
        closing, name = name_m.group(1) == "/", name_m.group(2).lower()
        if name in ("note", "caution", "warning", "alert", "important", "tip"):
            if closing:
                return "\n"
            kind = "warning" if name == "alert" else name
            title = _sc_attr(tag, "title")
            return f"\n> **{kind.capitalize()}:**{(' ' + title) if title else ''}\n"
        if closing:
            return ""
        if name in ("glossary_tooltip",):
            return _sc_attr(tag, "text") or _sc_attr(tag, "term_id") or ""
        if name in ("ref", "relref"):
            return _sc_first_positional(tag) or ""
        if name == "heading":
            key = _sc_first_positional(tag) or ""
            return {
                "whatsnext": "What's next",
                "prerequisites": "Before you begin",
                "objectives": "Objectives",
                "cleanup": "Clean up",
            }.get(key, key.title())
        if name == "feature-state":
            state = _sc_attr(tag, "state") or ""
            ver = _sc_attr(tag, "for_k8s_version") or ""
            return f"**Feature state:** `{ver} [{state}]`" if state or ver else ""
        if name in ("skew", "param", "version"):
            key = _sc_first_positional(tag) or ""
            return params.get(key, "")
        if name in ("code_sample", "codenew", "code"):
            file = _sc_attr(tag, "file") or _sc_first_positional(tag)
            if file and resolve and (content := resolve(file)) is not None:
                lang = (_sc_attr(tag, "language") or file.rsplit(".", 1)[-1]).lower()
                lang = {"yml": "yaml"}.get(lang, lang)
                fence = "````" if "```" in content else "```"
                return f"\n{fence}{lang}\n# {file}\n{content.rstrip()}\n{fence}\n"
            return f"(example file: {file})" if file else ""
        if name == "include":
            file = _sc_first_positional(tag)
            if file and resolve and (content := resolve(file)) is not None:
                return split_front_matter(content)[1]
            return ""
        if name in ("tab",):
            tab = _sc_attr(tag, "name") or _sc_first_positional(tag)
            return f"\n**{tab}:**\n" if tab else ""
        return ""

    # Two passes resolve shortcodes nested inside included content.
    for _ in range(2):
        body = _HUGO_ANY.sub(repl, body)
    return body


_DOCUSAURUS_ADMON = re.compile(r"^:::(\w+)[^\n]*\n(.*?)^:::\s*$", re.M | re.S)
_MDX_IMPORT = re.compile(r"^(?:import|export)\s.+?$", re.M)


_RAW_IMPORT = re.compile(r"""^import\s+(\w+)\s+from\s+['"]!!raw-loader!([^'"]+)['"];?\s*$""", re.M)
_CODEBLOCK = re.compile(
    r"""<CodeBlock(?:\s+language=["'{]*([\w+-]+)["'}]*)?[^>]*>\s*\{(\w+)\}\s*</CodeBlock>"""
)
_JSX_OPEN = re.compile(r"^\s*<(Tabs|TabItem)\b([^>]*)>\s*$")
_JSX_CLOSE = re.compile(r"^\s*</(Tabs|TabItem)>\s*$")


def clean_docusaurus(body: str, resolve: Resolver | None = None) -> str:
    """Docusaurus MDX: inline `!!raw-loader!` code imports used by <CodeBlock>, turn
    <TabItem label=…> into a bold label, drop JSX wrappers and de-indent their content (so
    CommonMark does not mistake it for an indented code block), and convert `:::kind`
    admonitions."""
    imports = {m.group(1): m.group(2) for m in _RAW_IMPORT.finditer(body)}
    body = _MDX_IMPORT.sub("", body)

    def codeblock(m: re.Match[str]) -> str:
        lang, name = (m.group(1) or "").lower(), m.group(2)
        path = imports.get(name)
        content = resolve(path) if (path and resolve) else None
        if content is None:
            return f"(example file: {path or name})"
        if not lang and path and "." in path.rsplit("/", 1)[-1]:
            lang = path.rsplit(".", 1)[-1].lower()
            lang = {"tf": "hcl", "txt": "", "yml": "yaml"}.get(lang, lang)
        fence = "````" if "```" in content else "```"
        return f"\n\n{fence}{lang}\n{content.rstrip()}\n{fence}\n\n"

    out: list[str] = []
    depth = 0
    for ln in body.split("\n"):
        if m := _JSX_OPEN.match(ln):
            depth += 1
            if m.group(1) == "TabItem":
                label = re.search(r"""label=\{?["']([^"']+)["']""", m.group(2))
                out.append(f"\n**{label.group(1)}:**\n" if label else "")
            continue
        if _JSX_CLOSE.match(ln):
            depth = max(0, depth - 1)
            continue
        out.append(ln.lstrip() if depth else ln)
    body = _CODEBLOCK.sub(codeblock, "\n".join(out))

    def admon(m: re.Match[str]) -> str:
        kind = m.group(1).lower()
        inner = "\n".join("> " + ln if ln.strip() else ">" for ln in m.group(2).splitlines())
        return f"> **{kind.capitalize()}:**\n{inner}\n"

    return _DOCUSAURUS_ADMON.sub(admon, body)


_MKDOCS_ADMON = re.compile(r'^(!!!|\?\?\?\+?)\s+(\w+)(?:\s+"([^"]*)")?\s*$')


def clean_mkdocs(body: str) -> str:
    """MkDocs-Material admonitions (`!!! warning "Title"` + 4-space indented body) are
    rewritten as a bold label followed by the de-indented body, so code inside them stays
    a top-level code block (and its commands remain extractable)."""
    out: list[str] = []
    lines = body.split("\n")
    i = 0
    while i < len(lines):
        m = _MKDOCS_ADMON.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        kind, title = m.group(2).lower(), m.group(3) or ""
        out.append("")
        out.append(f"**{kind.capitalize()}:** {title}".rstrip())
        out.append("")
        i += 1
        while i < len(lines) and (lines[i].startswith("    ") or not lines[i].strip()):
            # stop at a blank line followed by a non-indented line
            if (
                not lines[i].strip()
                and i + 1 < len(lines)
                and lines[i + 1].strip()
                and not lines[i + 1].startswith("    ")
            ):
                break
            out.append(lines[i][4:] if lines[i].startswith("    ") else "")
            i += 1
    return "\n".join(out)


_TLDR_ALT = re.compile(r"\{\{\[([^\]|]+)\|[^\]]*\]\}\}")  # {{[-a|--all]}} -> -a
_TLDR_PH = re.compile(r"\{\{(.+?)\}\}")  # {{path/to/file}} -> <path/to/file>


def tldr_command(raw: str) -> str:
    cmd = _TLDR_ALT.sub(lambda m: m.group(1), raw)
    return _TLDR_PH.sub(lambda m: f"<{m.group(1)}>", cmd)


def clean_tldr(body: str) -> str:
    """tldr pages: turn each example's backticked command line into a fenced block so
    commands become atomic, extractable code."""
    out = []
    for line in body.splitlines():
        s = line.strip()
        if len(s) > 2 and s.startswith("`") and s.endswith("`") and s.count("`") == 2:
            out.append(f"```sh\n{tldr_command(s[1:-1])}\n```")
        else:
            out.append(line)
    return "\n".join(out)


# --------------------------------------------------------------------------- block extraction


def _admonition_kind(text: str) -> str:
    head = text.lstrip("> \t").lower()
    m = re.match(r"\[!(\w+)\]", head)
    if m:
        return m.group(1)
    m = re.match(r"\*\*(\w+):?\*\*", head)
    if m and m.group(1) in _ADMONITION_WORDS:
        return m.group(1)
    return ""


def _strip_html_comments(s: str) -> str:
    return re.sub(r"<!--.*?-->", "", s, flags=re.S)


def parse_markdown(
    text: str,
    flavor: str = "plain",
    *,
    params: dict[str, str] | None = None,
    resolve: Resolver | None = None,
    fallback_title: str = "",
) -> ParsedDocument:
    text = text.replace("\r\n", "\n").lstrip("\ufeff")
    meta, body = split_front_matter(text)
    if flavor == "hugo":
        body = clean_hugo(body, params=params, resolve=resolve)
    elif flavor == "docusaurus":
        body = clean_docusaurus(body, resolve=resolve)
    elif flavor == "tldr":
        body = clean_tldr(body)
    elif flavor == "mkdocs":
        body = clean_mkdocs(body)
    body = _strip_html_comments(body)

    lines = body.split("\n")
    tokens = _MD.parse(body)
    blocks: list[Block] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok.level != 0 or tok.map is None or tok.nesting == -1:
            i += 1
            continue
        start, end = tok.map
        raw = "\n".join(lines[start:end]).strip("\n")
        t = tok.type
        if t == "heading_open":
            inline = tokens[i + 1].content if i + 1 < len(tokens) else ""
            # drop Hugo/Pandoc heading attributes: "Container restarts {#restart-policy}"
            heading = re.sub(r"\s*\{[#.][^}]*\}\s*$", "", inline.strip())
            blocks.append(Block(BlockKind.HEADING, heading, level=int(tok.tag[1])))
        elif t in ("fence", "code_block"):
            lang = (tok.info or "").strip().split()[0].lower() if tok.info else ""
            blocks.append(Block(BlockKind.CODE, raw, lang=lang))
        elif t == "table_open":
            blocks.append(Block(BlockKind.TABLE, raw))
        elif t in ("bullet_list_open", "ordered_list_open"):
            blocks.append(Block(BlockKind.LIST, raw, level=1 if t.startswith("ordered") else 0))
        elif t == "blockquote_open":
            kind = _admonition_kind(raw)
            if kind:
                blocks.append(Block(BlockKind.ADMONITION, raw, admonition=kind))
            else:
                blocks.append(Block(BlockKind.PARAGRAPH, raw))
        elif t == "html_block":
            stripped = re.sub(r"<[^>]+>", "", raw).strip()
            if stripped:
                blocks.append(Block(BlockKind.PARAGRAPH, stripped))
        elif t == "paragraph_open" and raw.strip():
            blocks.append(Block(BlockKind.PARAGRAPH, raw))
        # hr and anything else: dropped
        # skip to the matching close token
        if tok.nesting == 1:
            depth = 1
            i += 1
            while i < len(tokens) and depth:
                depth += tokens[i].nesting if tokens[i].level == 0 else 0
                i += 1
            continue
        i += 1

    title = meta.get("title", "")
    if not title:
        for b in blocks:
            if b.kind is BlockKind.HEADING and b.level == 1:
                title = b.text
                break
    if flavor == "tldr":
        # tldr: "> description" blockquote is a summary, not an admonition
        for b in blocks:
            if b.kind is BlockKind.PARAGRAPH and b.text.startswith(">"):
                b.text = "\n".join(ln.lstrip("> ").rstrip() for ln in b.text.splitlines())
    return ParsedDocument(title=title or fallback_title, blocks=blocks, meta=meta)
