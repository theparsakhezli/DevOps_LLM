"""nginx.org documentation XML (module.dtd / article.dtd).

Each <directive> becomes its own sub-section with a Syntax / Default / Context summary,
so every directive is an individually retrievable unit with its own examples. Uses the
same DTD-stripping `prepare()` as the DocBook parser (no entity expansion).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET  # nosec B405

from devopsllm.core.types import Block, BlockKind, ParsedDocument
from devopsllm.ingestion.parsers.docbook import DocBookError, prepare

_CODE_INLINE = {"literal", "path", "c-def", "c-func", "command", "header", "http-status"}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _inline(el: ET.Element) -> str:
    parts = [el.text or ""]
    for c in el:
        tag = c.tag if isinstance(c.tag, str) else ""
        inner = _inline(c)
        if tag in _CODE_INLINE or tag == "var":
            parts.append(f"`{_norm(inner)}`")
        elif tag == "value":
            parts.append(f"<{_norm(inner)}>")
        elif tag in ("emphasis", "i"):
            parts.append(f"*{_norm(inner)}*")
        elif tag == "b":
            parts.append(f"**{_norm(inner)}**")
        elif tag == "br":
            parts.append("\n")
        elif tag == "link":
            url = c.get("url")
            text = _norm(inner) or c.get("id", "") or c.get("doc", "")
            parts.append(f"[{text}]({url})" if url and url.startswith("http") else text)
        else:
            parts.append(inner)
        parts.append(c.tail or "")
    return "".join(parts)


def _syntax(el: ET.Element) -> str:
    """Render <syntax> like nginx.org: `name <value> [literal] | off;`."""
    parts = [el.text or ""]
    for c in el:
        if c.tag == "value":
            parts.append(_norm("".join(c.itertext())))
        else:
            parts.append("".join(c.itertext()))
        parts.append(c.tail or "")
    return _norm("".join(parts))


def _verbatim(text: str) -> str:
    lines = [ln.rstrip() for ln in text.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


class _Walker:
    def __init__(self) -> None:
        self.blocks: list[Block] = []

    def para(self, text: str) -> None:
        t = _norm(text)
        if t:
            self.blocks.append(Block(BlockKind.PARAGRAPH, t))

    def code(self, el: ET.Element, lang: str = "nginx") -> None:
        body = _verbatim("".join(el.itertext()))
        if body:
            self.blocks.append(Block(BlockKind.CODE, f"```{lang}\n{body}\n```", lang=lang))

    def mixed(self, el: ET.Element) -> None:
        buf = [el.text or ""]
        for c in el:
            if c.tag in ("example", "programlisting"):
                self.para("".join(buf))
                buf = []
                self.code(c)
            elif c.tag in ("list", "note", "table"):
                self.para("".join(buf))
                buf = []
                self.walk(c, 9)
            else:
                tmp = ET.Element("x")
                tmp.append(c)
                buf.append(_inline(tmp))
                continue
            buf.append(c.tail or "")
        self.para("".join(buf))

    def render(self, el: ET.Element) -> str:
        sub = _Walker()
        sub.mixed(el)
        return "\n\n".join(b.text for b in sub.blocks)

    def directive(self, el: ET.Element, level: int) -> None:
        name = el.get("name", "")
        self.blocks.append(Block(BlockKind.HEADING, name, level=level))
        summary: list[str] = []
        syntaxes = [f"`{name} {_syntax(s)};`".replace(" ;`", ";`") for s in el.findall("syntax")]
        if syntaxes:
            summary.append("**Syntax:** " + " or ".join(syntaxes))
        d = el.find("default")
        if d is not None:
            dv = _norm("".join(d.itertext()))
            summary.append(f"**Default:** `{name} {dv};`" if dv else "**Default:** —")
        ctx = [_norm("".join(c.itertext())) for c in el.findall("context")]
        if ctx:
            summary.append("**Context:** " + ", ".join(ctx))
        ap = el.find("appeared-in")
        if ap is not None and (av := _norm("".join(ap.itertext()))):
            summary.append(f"**Appeared in:** {av}")
        if summary:
            self.blocks.append(Block(BlockKind.PARAGRAPH, "  \n".join(summary)))
        for c in el:
            if c.tag not in ("syntax", "default", "context", "appeared-in"):
                self.walk(c, level + 1)

    def walk(self, el: ET.Element, level: int) -> None:
        tag = el.tag if isinstance(el.tag, str) else ""
        if tag == "section":
            if name := el.get("name"):
                self.blocks.append(Block(BlockKind.HEADING, name, level=level))
            for c in el:
                self.walk(c, level + 1)
        elif tag == "directive":
            self.directive(el, level)
        elif tag == "para":
            self.mixed(el)
        elif tag in ("example", "programlisting"):
            self.code(el)
        elif tag == "note":
            text = self.render(el)
            quoted = "\n".join("> " + ln if ln else ">" for ln in text.split("\n"))
            self.blocks.append(
                Block(BlockKind.ADMONITION, f"> **Note:**\n{quoted}", admonition="note")
            )
        elif tag == "list":
            if el.get("type") == "tag":
                names = el.findall("tag-name")
                descs = el.findall("tag-desc")
                for n, d in zip(names, descs, strict=False):
                    body = self.render(d).replace("\n", "\n    ")
                    self.blocks.append(
                        Block(BlockKind.DEFINITION, f"{_norm(_inline(n))}\n    {body}")
                    )
            else:
                ordered = el.get("type") == "enum"
                items = [self.render(li).replace("\n", "\n   ") for li in el.findall("listitem")]
                lines = [f"{i}. {t}" if ordered else f"- {t}" for i, t in enumerate(items, 1)]
                if lines:
                    self.blocks.append(Block(BlockKind.LIST, "\n".join(lines), level=int(ordered)))
        elif tag == "table":
            rows = []
            for tr in el.findall("tr"):
                cells = [
                    _norm(_inline(td)).replace("|", "\\|") for td in tr if td.tag in ("td", "th")
                ]
                rows.append(cells)
            if rows:
                width = max(len(r) for r in rows)
                rows = [r + [""] * (width - len(r)) for r in rows]
                md = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
                md += ["| " + " | ".join(r) + " |" for r in rows[1:]]
                self.blocks.append(Block(BlockKind.TABLE, "\n".join(md)))
        else:
            for c in el:
                self.walk(c, level)


def parse_nginx_xml(text: str, fallback_title: str = "") -> ParsedDocument:
    try:
        root = ET.fromstring(prepare(text))  # noqa: S314  # nosec B314
    except ET.ParseError as e:
        raise DocBookError(f"not well-formed: {e}") from e
    top = next((c for c in root if c.tag in ("module", "article")), None)
    if top is None:
        return ParsedDocument(title=fallback_title, blocks=[])
    title = _norm(top.get("name", "")) or fallback_title
    meta = {}
    if link := top.get("link"):
        meta["link"] = link
    w = _Walker()
    for c in top:
        w.walk(c, 2)
    return ParsedDocument(title=title, blocks=w.blocks, meta=meta)
