"""DocBook (XML-compatible SGML) parser: PostgreSQL docs and systemd man pages.

Security: the DOCTYPE (with its internal subset) is stripped before parsing and any
remaining `<!ENTITY` declaration is rejected, so no entity expansion or external
resolution can happen. Entity *references* are replaced textually from a fixed table plus
per-source values.
"""

from __future__ import annotations

import html
import re
import textwrap

# DTDs and entity declarations are stripped/rejected before parsing (see module docstring).
import xml.etree.ElementTree as ET  # nosec B405

from devopsllm.core.types import Block, BlockKind, ParsedDocument

_ENTITIES = {
    "mdash": "—",
    "ndash": "–",
    "nbsp": " ",
    "hellip": "…",
    "minus": "-",
    "times": "×",
    "lsquo": "'",
    "rsquo": "'",
    "ldquo": '"',
    "rdquo": '"',
    "copy": "©",
    "reg": "®",
    "trade": "™",
    "le": "≤",
    "ge": "≥",
    "ne": "≠",
    "deg": "°",
    "rarr": "→",
    "larr": "←",
    "bull": "•",
    "middot": "·",
    "shy": "",
    "zwsp": "",
    "dollar": "$",
    "percnt": "%",
}
_XML_BUILTIN = {"lt", "gt", "amp", "quot", "apos"}

SECTION_TAGS = {
    "chapter",
    "sect1",
    "sect2",
    "sect3",
    "sect4",
    "sect5",
    "section",
    "refsect1",
    "refsect2",
    "refsect3",
    "simplesect",
    "appendix",
    "partintro",
    "article",
    "preface",
    "part",
    "reference",
    "refsynopsisdiv",
    "example",
    "procedure",
}
PARA_TAGS = {"para", "simpara", "formalpara"}
CODE_TAGS = {"programlisting", "screen", "synopsis", "literallayout", "funcsynopsis", "cmdsynopsis"}
ADMON_TAGS = {"note", "tip", "warning", "caution", "important"}
LIST_TAGS = {"itemizedlist", "orderedlist", "simplelist", "segmentedlist"}
SKIP_TAGS = {
    "indexterm",
    "remark",
    "comment",
    "refentryinfo",
    "info",
    "sectioninfo",
    "bookinfo",
    "titleabbrev",
    "anchor",
    "colspec",
    "spanspec",
}
INLINE_CODE = {
    "literal",
    "command",
    "option",
    "varname",
    "filename",
    "type",
    "function",
    "parameter",
    "envar",
    "userinput",
    "computeroutput",
    "systemitem",
    "constant",
    "structname",
    "structfield",
    "symbol",
    "token",
    "returnvalue",
    "sgmltag",
    "markup",
    "classname",
    "property",
    "prompt",
    "keycap",
}


class DocBookError(ValueError):
    pass


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def prepare(text: str, entities: dict[str, str] | None = None) -> str:
    """Strip XML decl / DOCTYPE, resolve entity references textually, wrap in a root."""
    text = re.sub(r"<\?xml[^>]*\?>", "", text)
    # DOCTYPE with optional internal subset [...]
    text = re.sub(r"<!DOCTYPE[^\[>]*(\[.*?\])?\s*>", "", text, flags=re.S)
    if re.search(r"<!(ENTITY|DOCTYPE)", text):
        raise DocBookError("entity/doctype declarations are not allowed")
    table = {**_ENTITIES, **(entities or {})}

    def ent(m: re.Match[str]) -> str:
        name = m.group(1)
        if name in _XML_BUILTIN:
            return m.group(0)
        # escape: the reference may sit inside an attribute value (e.g. &ldquo; in a title)
        return html.escape(table.get(name, name), quote=True)

    text = re.sub(r"&([A-Za-z_][\w.-]*);", ent, text)
    return f"<dbroot>{text}</dbroot>"


# ---------------------------------------------------------------------------- inline text


def inline(el: ET.Element) -> str:
    """Flatten inline markup to Markdown-ish text."""
    parts: list[str] = [el.text or ""]
    for child in el:
        tag = _local(child.tag)
        if tag in SKIP_TAGS or tag == "footnote":
            pass
        elif tag in INLINE_CODE:
            inner = inline(child).strip()
            parts.append(f"`{inner}`" if inner else "")
        elif tag == "replaceable":
            parts.append(f"<{inline(child).strip()}>")
        elif tag == "xref":
            parts.append(f"[{child.get('linkend', '')}]")
        elif tag in ("ulink", "link"):
            txt = inline(child).strip()
            url = child.get("url") or child.get("{http://www.w3.org/1999/xlink}href") or ""
            parts.append(f"[{txt}]({url})" if txt and url.startswith("http") else txt or url)
        elif tag == "citerefentry":
            title = child.find(".//{*}refentrytitle")
            vol = child.find(".//{*}manvolnum")
            if title is None:
                title = child.find(".//refentrytitle")
            if vol is None:
                vol = child.find(".//manvolnum")
            t = inline(title) if title is not None else ""
            v = inline(vol) if vol is not None else ""
            parts.append(f"{t}({v})" if v else t)
        elif tag in ("emphasis", "firstterm", "glossterm", "citetitle"):
            parts.append(f"*{inline(child).strip()}*")
        elif tag == "quote":
            parts.append(f'"{inline(child)}"')
        elif tag == "arg":
            parts.append(_arg(child))
        else:
            parts.append(inline(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _arg(el: ET.Element) -> str:
    """cmdsynopsis <arg choice="opt|req|plain" rep="repeat">."""
    inner = _norm(inline(el))
    if el.get("rep") == "repeat":
        inner += "..."
    choice = el.get("choice", "opt")
    if choice == "opt":
        return f"[{inner}]"
    if choice == "req":
        return f"{{{inner}}}"
    return inner


def _verbatim(text: str) -> str:
    """Drop whitespace-only leading/trailing lines and the common indentation that comes
    from the surrounding XML layout; interior lines are kept exactly."""
    lines = [ln.rstrip() for ln in text.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return textwrap.dedent("\n".join(lines))


def _code_text(el: ET.Element) -> str:
    """Verbatim text of a code element, keeping line breaks; inline markup flattened
    without backticks (it is already code)."""
    if _local(el.tag) == "cmdsynopsis":
        bits = []
        for child in el:
            tag = _local(child.tag)
            if tag == "command":
                bits.append(_norm(inline(child)))
            elif tag == "arg":
                bits.append(_arg(child))
            elif tag == "group":
                alts = [_arg(a).strip("[]{}") for a in child if _local(a.tag) == "arg"]
                g = " | ".join(alts)
                bits.append(f"[{g}]" if child.get("choice", "opt") == "opt" else f"{{{g}}}")
            elif tag == "sbr":
                bits.append("\n   ")
        return " ".join(bits).replace(" \n", "\n")
    parts: list[str] = [el.text or ""]
    for child in el:
        tag = _local(child.tag)
        if tag not in SKIP_TAGS:
            parts.append(_code_text(child) if tag in CODE_TAGS else "".join(child.itertext()))
        parts.append(child.tail or "")
    return "".join(parts)


# ---------------------------------------------------------------------------- blocks


class _Walker:
    def __init__(self) -> None:
        self.blocks: list[Block] = []

    def heading(self, text: str, level: int) -> None:
        if text:
            self.blocks.append(Block(BlockKind.HEADING, text, level=min(level, 6)))

    def para_text(self, text: str) -> None:
        t = _norm(text)
        if t:
            self.blocks.append(Block(BlockKind.PARAGRAPH, t))

    def mixed(self, el: ET.Element, depth: int) -> None:
        """A paragraph that may contain block children (programlisting inside para)."""
        buf = [el.text or ""]
        for child in el:
            tag = _local(child.tag)
            if tag in CODE_TAGS | ADMON_TAGS | LIST_TAGS | {
                "variablelist",
                "table",
                "informaltable",
                "example",
            }:
                self.para_text("".join(buf))
                buf = []
                self.walk(child, depth)
            elif tag == "title":
                pass
            else:
                tmp = ET.Element("x")
                tmp.text = ""
                tmp.append(child)
                buf.append(inline(tmp))
                continue  # tail already included by inline()
            buf.append(child.tail or "")
        self.para_text("".join(buf))

    def render(self, el: ET.Element) -> str:
        """Render a container (list item, definition body, admonition) to Markdown text."""
        sub = _Walker()
        for child in el:
            sub.walk(child, 99)
        if el.text and el.text.strip():
            sub.blocks.insert(0, Block(BlockKind.PARAGRAPH, _norm(el.text)))
        return "\n\n".join(b.text for b in sub.blocks if b.kind is not BlockKind.HEADING)

    def walk(self, el: ET.Element, depth: int) -> None:
        tag = _local(el.tag)
        if tag in SKIP_TAGS or not tag:
            return
        if tag == "refentry":
            self.refentry(el, depth)
        elif tag in SECTION_TAGS:
            title = el.find("{*}title")
            if title is None:
                title = el.find("title")
            name = (
                _norm(inline(title))
                if title is not None
                else ("Synopsis" if tag == "refsynopsisdiv" else "")
            )
            self.heading(name, depth)
            for child in el:
                if child is not title:
                    self.walk(child, depth + 1)
        elif tag in PARA_TAGS:
            self.mixed(el, depth)
        elif tag in CODE_TAGS:
            body = _verbatim(_code_text(el))
            if body:
                lang = (el.get("language") or ("console" if tag == "screen" else "")).lower()
                fence = "````" if "```" in body else "```"
                self.blocks.append(
                    Block(BlockKind.CODE, f"{fence}{lang}\n{body}\n{fence}", lang=lang)
                )
        elif tag == "variablelist":
            title = el.find("{*}title")
            if title is not None:
                self.para_text(f"**{_norm(inline(title))}**")
            for entry in el:
                if _local(entry.tag) != "varlistentry":
                    if _local(entry.tag) in PARA_TAGS:
                        self.mixed(entry, depth)
                    continue
                terms = [_norm(inline(t)) for t in entry if _local(t.tag) == "term"]
                item = next((c for c in entry if _local(c.tag) == "listitem"), None)
                body = self.render(item) if item is not None else ""
                body = "\n".join("    " + ln if ln else "" for ln in body.split("\n"))
                self.blocks.append(Block(BlockKind.DEFINITION, "\n".join(terms) + "\n" + body))
        elif tag in LIST_TAGS:
            ordered = tag == "orderedlist"
            items = [c for c in el if _local(c.tag) in ("listitem", "member", "seglistitem")]
            lines = []
            for i, it in enumerate(items, 1):
                text = self.render(it) if _local(it.tag) == "listitem" else _norm(inline(it))
                text = text.replace("\n", "\n   ")
                lines.append(f"{i}. {text}" if ordered else f"- {text}")
            if lines:
                self.blocks.append(Block(BlockKind.LIST, "\n".join(lines), level=int(ordered)))
        elif tag in ADMON_TAGS:
            text = self.render(el)
            quoted = "\n".join("> " + ln if ln else ">" for ln in text.split("\n"))
            self.blocks.append(
                Block(BlockKind.ADMONITION, f"> **{tag.capitalize()}:**\n{quoted}", admonition=tag)
            )
        elif tag in ("table", "informaltable"):
            self.table(el)
        else:
            if el.text and el.text.strip():
                self.para_text(el.text)
            for child in el:
                self.walk(child, depth)
                if child.tail and child.tail.strip():
                    self.para_text(child.tail)

    def table(self, el: ET.Element) -> None:
        title = el.find("{*}title")
        if title is not None:
            self.para_text(f"**{_norm(inline(title))}**")
        rows = [r for r in el.iter() if _local(r.tag) == "row"]
        if not rows:
            return
        matrix = [
            [_norm(inline(e)).replace("|", "\\|") for e in r if _local(e.tag) == "entry"]
            for r in rows
        ]
        width = max(len(r) for r in matrix)
        matrix = [r + [""] * (width - len(r)) for r in matrix]
        md = ["| " + " | ".join(matrix[0]) + " |", "|" + "---|" * width]
        md += ["| " + " | ".join(r) + " |" for r in matrix[1:]]
        self.blocks.append(Block(BlockKind.TABLE, "\n".join(md)))

    def refentry(self, el: ET.Element, depth: int) -> None:
        for child in el:
            tag = _local(child.tag)
            if tag in ("refmeta", "refnamediv"):
                continue
            self.walk(child, depth + 1)


def parse_docbook(
    text: str, entities: dict[str, str] | None = None, fallback_title: str = ""
) -> ParsedDocument:
    try:
        root = ET.fromstring(prepare(text, entities))  # noqa: S314  # nosec B314
    except ET.ParseError as e:
        raise DocBookError(f"not well-formed after entity substitution: {e}") from e
    top = next((c for c in root if _local(c.tag) not in SKIP_TAGS), None)
    if top is None:
        return ParsedDocument(title=fallback_title, blocks=[])
    meta: dict[str, str] = {}
    if top.get("id"):
        meta["id"] = str(top.get("id"))
    title = ""
    if _local(top.tag) == "refentry":
        rt = top.find(".//{*}refentrytitle")
        if rt is None:
            rt = top.find(".//refentrytitle")
        mv = top.find(".//{*}manvolnum")
        if mv is None:
            mv = top.find(".//manvolnum")
        rp = top.find(".//{*}refpurpose")
        if rp is None:
            rp = top.find(".//refpurpose")
        name = _norm(inline(rt)) if rt is not None else fallback_title
        vol = _norm(inline(mv)) if mv is not None else ""
        meta["man_name"], meta["man_section"] = name.strip("`"), vol
        title = f"{name.strip('`')}({vol})" if vol else name
        if rp is not None:
            title += f" — {_norm(inline(rp))}"
    else:
        t = top.find("{*}title")
        if t is None:
            t = top.find("title")
        title = _norm(inline(t)) if t is not None else fallback_title
    w = _Walker()
    w.walk(top, 1)
    blocks = w.blocks
    if blocks and blocks[0].kind is BlockKind.HEADING and blocks[0].text == title:
        blocks = blocks[1:]
    return ParsedDocument(title=title, blocks=blocks, meta=meta)
