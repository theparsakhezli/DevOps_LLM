"""roff man-page parser for man(7) and mdoc(7) sources.

Converts a man page into the normalised block list: sections become headings,
.TP/.IP/.It items become DEFINITION blocks (one per option), and .nf/.EX/.Bd -literal
regions become CODE blocks. This is a pragmatic subset: enough for coreutils, iproute2,
systemd, OpenSSH, etc. Unknown requests are ignored, never executed.
"""

from __future__ import annotations

import gzip
import re
import shlex
from pathlib import Path

from devopsllm.core.types import Block, BlockKind, ParsedDocument

# ----------------------------------------------------------------------------- escapes

_SPECIAL = {
    "em": "—",
    "en": "–",
    "hy": "-",
    "aq": "'",
    "dq": '"',
    "lq": '"',
    "rq": '"',
    "oq": "'",
    "cq": "'",
    "bu": "•",
    "co": "©",
    "rg": "®",
    "tm": "™",
    "mi": "-",
    "ti": "~",
    "ha": "^",
    "ga": "`",
    "rs": "\\",
    "sl": "/",
    "lh": "<=",
    "rh": "=>",
    "->": "->",
    "<-": "<-",
    "<=": "<=",
    ">=": ">=",
    "!=": "!=",
    "==": "==",
    "pl": "+",
    "mu": "x",
    "di": "/",
    "+-": "+-",
    "de": "°",
    "Fo": "«",
    "Fc": "»",
    "ba": "|",
    "or": "|",
    "at": "@",
    "sh": "#",
    "Do": "$",
    "lB": "[",
    "rB": "]",
    "lC": "{",
    "rC": "}",
}


def unescape(s: str) -> str:
    s = re.sub(r"\\f(?:\[[^\]]*\]|\(..|.)", "", s)  # font changes
    s = re.sub(r"\\\*(?:\[[^\]]*\]|\(..|.)", "", s)  # string registers
    s = re.sub(r"\\s[+-]?\d", "", s)  # size changes
    s = re.sub(r"\\[hvwlLoDbXZ]'[^']*'", "", s)  # motion/drawing
    s = re.sub(r"\\n(?:\[[^\]]*\]|\(..|.)", "", s)  # number registers
    s = re.sub(r"\\\[(\w+)\]", lambda m: _SPECIAL.get(m.group(1), ""), s)
    s = re.sub(r"\\\((..)", lambda m: _SPECIAL.get(m.group(1), ""), s)
    s = s.replace("\\-", "-").replace("\\e", "\\").replace("\\&", "").replace("\\|", "")
    s = s.replace("\\^", "").replace("\\ ", " ").replace("\\~", " ").replace("\\0", " ")
    s = s.replace("\\c", "").replace("\\:", "").replace("\\%", "").replace("\\.", ".")
    s = s.replace("\\'", "'").replace("\\`", "`")
    return s


def _args(line: str) -> list[str]:
    try:
        return shlex.split(line, posix=True)
    except ValueError:
        return line.split()


# ----------------------------------------------------------------------------- builder


class _Builder:
    def __init__(self) -> None:
        self.blocks: list[Block] = []
        self.para: list[str] = []
        self.code: list[str] | None = None
        self.term: str | None = None
        self.term_body: list[str] = []

    def text(self, s: str) -> None:
        if self.code is not None:
            self.code.append(s)
        elif self.term is not None:
            self.term_body.append(s)
        else:
            self.para.append(s)

    def flush_para(self) -> None:
        if self.para:
            txt = re.sub(r"[ \t]+", " ", " ".join(p.strip() for p in self.para)).strip()
            if txt:
                self.blocks.append(Block(BlockKind.PARAGRAPH, txt))
            self.para = []

    def flush_term(self) -> None:
        if self.term is not None:
            body = re.sub(r"[ \t]+", " ", " ".join(x.strip() for x in self.term_body)).strip()
            self.blocks.append(
                Block(BlockKind.DEFINITION, f"{self.term.strip()}\n    {body}".rstrip())
            )
            self.term, self.term_body = None, []

    def flush(self) -> None:
        self.flush_para()
        self.flush_term()

    def start_term(self, term: str) -> None:
        if self.term is not None and not any(x.strip() for x in self.term_body):
            # several synopsis forms of the same option share one description
            self.term = f"{self.term}\n{term}"
            return
        self.flush()
        self.term = term

    def start_code(self) -> None:
        if self.code is None:
            # keep code inside a definition: flush the paragraph only
            self.flush_para()
            self.code = []

    def end_code(self) -> None:
        if self.code is not None:
            body = "\n".join(self.code).strip("\n")
            self.code = None
            if body.strip():
                block = Block(BlockKind.CODE, f"```\n{body}\n```", lang="")
                if self.term is not None:
                    # attach the example to the option it belongs to
                    self.term_body.append("\n" + block.text + "\n")
                else:
                    self.blocks.append(block)

    def heading(self, text: str, level: int) -> None:
        self.end_code()
        self.flush()
        self.blocks.append(
            Block(
                BlockKind.HEADING,
                text.strip().title() if text.isupper() else text.strip(),
                level=level,
            )
        )


# ----------------------------------------------------------------------------- man(7)


def _alt_fonts(args: list[str]) -> str:
    return "".join(args)


def _parse_man(lines: list[str]) -> tuple[str, str, list[Block]]:
    b = _Builder()
    name, section = "", ""
    pending_tp = False
    for raw in lines:
        if raw.startswith(('.\\"', "'\\\"", ".\\#")) or raw.strip() in (".", "'"):
            continue
        if not raw.startswith((".", "'")):
            line = unescape(raw)
            if pending_tp:
                b.start_term(line)
                pending_tp = False
            else:
                b.text(line)
            continue
        m = re.match(r"^[.']\s*(\S+)\s*(.*)$", raw)
        if not m:
            continue
        req, rest = m.group(1), m.group(2)
        args = [unescape(a) for a in _args(rest)]
        joined = " ".join(args)
        if req == "TH":
            name = args[0] if args else ""
            section = args[1] if len(args) > 1 else ""
        elif req == "SH":
            b.heading(joined, 2)
        elif req == "SS":
            b.heading(joined, 3)
        elif req in ("PP", "LP", "P"):
            b.end_code() if b.code is not None else None
            b.flush()
        elif req == "TP":
            b.flush()
            pending_tp = True
        elif req in ("IP", "TQ"):
            if args and args[0] and args[0] not in ("\\(bu", "•", "-", "*"):
                b.start_term(args[0])
            else:
                b.flush_para()
        elif req in ("nf", "EX"):
            b.start_code()
        elif req in ("fi", "EE"):
            b.end_code()
        elif req in ("B", "I", "SM", "SB"):
            text = joined
            if pending_tp:
                b.start_term(text)
                pending_tp = False
            else:
                b.text(text)
        elif req in ("BR", "RB", "BI", "IB", "IR", "RI"):
            text = _alt_fonts(args)
            if pending_tp:
                b.start_term(text)
                pending_tp = False
            else:
                b.text(text)
        elif req == "br":
            if b.code is None:
                b.text("\n")
        elif req == "sp":
            if b.code is not None:
                b.code.append("")
            else:
                b.flush_para()
        elif req in ("UR", "MT"):
            b.text(joined)
        # RS/RE/in/ad/na/hy/nh/ft/ds/so/… ignored
    b.end_code()
    b.flush()
    return name, section, b.blocks


# ----------------------------------------------------------------------------- mdoc(7)

_MDOC_CALLABLE = {
    "Ad",
    "An",
    "Ar",
    "Cd",
    "Cm",
    "Dv",
    "Er",
    "Ev",
    "Fa",
    "Fl",
    "Fn",
    "Ft",
    "Ic",
    "Li",
    "Nm",
    "Pa",
    "Va",
    "Vt",
    "Xr",
    "Em",
    "Sy",
    "Ql",
    "Op",
    "Oo",
    "Oc",
    "Pq",
    "Po",
    "Pc",
    "Dq",
    "Do",
    "Dc",
    "Sq",
    "So",
    "Sc",
    "Bq",
    "Bo",
    "Bc",
    "Brq",
    "Bro",
    "Brc",
    "Aq",
    "Ao",
    "Ac",
    "Qq",
    "Ns",
    "No",
    "Tn",
    "Ux",
    "Bx",
    "At",
    "St",
    "Lk",
    "Mt",
    "Ms",
    "Sx",
    "Sm",
    "Xo",
    "Xc",
}
_ENCLOSE = {
    "Op": ("[", "]"),
    "Pq": ("(", ")"),
    "Dq": ('"', '"'),
    "Sq": ("'", "'"),
    "Bq": ("[", "]"),
    "Brq": ("{", "}"),
    "Aq": ("<", ">"),
    "Qq": ('"', '"'),
    "Ql": ("`", "`"),
}
_OPEN = {"Oo": "[", "Po": "(", "Do": '"', "So": "'", "Bo": "[", "Bro": "{", "Ao": "<"}
_CLOSE = {"Oc": "]", "Pc": ")", "Dc": '"', "Sc": "'", "Bc": "]", "Brc": "}", "Ac": ">"}
_PUNCT = {".", ",", ";", ":", ")", "]", "?", "!", "}"}


class _MdocRenderer:
    """Renders one mdoc macro line (or an .It … .Xo/.Xc group) to plain text.

    Spacing mode (.Sm off/on) persists across lines, as in mandoc."""

    def __init__(self) -> None:
        self.name = ""
        self.spacing = True
        self.just_off = False  # spacing was switched off and nothing emitted since

    def render(self, tokens: list[str]) -> str:
        out: list[str] = []
        nospace = False
        force_space = False
        closers: list[str] = []
        cur: str | None = None

        def emit(s: str, kind: str = "word") -> None:
            nonlocal nospace, force_space
            if not s:
                return
            if (
                out
                and (self.spacing or force_space)
                and not nospace
                and kind not in ("close", "punct")
            ):
                out.append(" ")
            force_space = False
            out.append(s)
            nospace = kind == "open"

        def next_is_word(i: int) -> bool:
            return (
                i + 1 < len(tokens)
                and tokens[i + 1] not in _MDOC_CALLABLE
                and tokens[i + 1] not in _PUNCT
            )

        i = 0
        while i < len(tokens):
            t = tokens[i]
            if t in _MDOC_CALLABLE:
                cur = t
                if t == "Ns":
                    nospace, cur = True, None
                elif t == "Sm":
                    if i + 1 < len(tokens) and tokens[i + 1] in ("on", "off"):
                        self.spacing = tokens[i + 1] == "on"
                        i += 1
                    else:
                        self.spacing = not self.spacing
                    if not self.spacing:
                        force_space = True  # the word right after .Sm off is still separated
                        self.just_off = True
                    cur = None
                elif t in ("Xo", "Xc"):
                    cur = None
                elif t in _ENCLOSE:
                    o, c = _ENCLOSE[t]
                    emit(o, "open")
                    closers.append(c)
                    cur = None
                elif t in _OPEN:
                    emit(_OPEN[t], "open")
                    cur = None
                elif t in _CLOSE:
                    emit(_CLOSE[t], "close")
                    cur = None
                elif t == "Fl" and not next_is_word(i):
                    emit("-")
                elif t == "Ar" and not next_is_word(i):
                    emit("file ...")
                elif t == "Nm" and not next_is_word(i):
                    emit(self.name)
                elif t == "Xr":
                    words: list[str] = []
                    while next_is_word(i) and len(words) < 2:
                        i += 1
                        words.append(tokens[i])
                    emit(f"{words[0]}({words[1]})" if len(words) == 2 else " ".join(words))
                    cur = None
                i += 1
                continue
            if t in _PUNCT:
                if closers and all(x in _PUNCT for x in tokens[i:]):
                    while closers:
                        emit(closers.pop(), "close")
                emit(t, "punct")
            elif cur == "Fl":
                emit("-" + t)
            else:
                emit(t)
            i += 1
        while closers:
            emit(closers.pop(), "close")
        return "".join(out)


def _parse_mdoc(lines: list[str]) -> tuple[str, str, list[Block]]:
    b = _Builder()
    r = _MdocRenderer()
    section = ""
    list_stack: list[str] = []
    xo: list[str] | None = None  # pending .It … .Xo tokens

    def add_text(s: str) -> None:
        # While spacing mode is off, continue the previous line without a space.
        target = b.term_body if b.term is not None else b.para
        if not r.spacing and not r.just_off and target and b.code is None:
            target[-1] = target[-1] + s
        else:
            b.text(s)
        r.just_off = False

    for raw in lines:
        if raw.startswith(('.\\"', ".\\#")) or raw.strip() == ".":
            continue
        if not raw.startswith("."):
            if xo is not None:
                xo.extend(_args(unescape(raw)))
            else:
                add_text(unescape(raw))
            continue
        m = re.match(r"^\.\s*(\S+)\s*(.*)$", raw)
        if not m:
            continue
        req, rest = m.group(1), m.group(2)
        toks = [unescape(a) for a in _args(rest)]
        if xo is not None:
            if req == "Xc":
                xo.extend(toks)
            else:
                xo.extend([req, *toks])
            if req == "Xc" or "Xc" in toks:
                b.start_term(r.render(xo))
                xo = None
            continue
        if req == "Sm":
            r.render([req, *toks])
        elif req == "Dt":
            r.name = toks[0].lower() if toks else ""
            section = toks[1] if len(toks) > 1 else ""
        elif req == "Sh":
            b.heading(" ".join(toks), 2)
        elif req == "Ss":
            b.heading(" ".join(toks), 3)
        elif req in ("Pp", "Lp"):
            b.flush()
        elif req == "Bl":
            b.flush()
            list_stack.append(" ".join(toks))
        elif req == "El":
            b.flush()
            if list_stack:
                list_stack.pop()
        elif req == "It":
            if toks and toks[-1] == "Xo":
                xo = toks[:-1]
                continue
            kind = list_stack[-1] if list_stack else ""
            term = r.render(toks)
            if "-bullet" in kind or "-dash" in kind or "-enum" in kind or not term:
                b.flush()
                b.text("• ")
            else:
                b.start_term(term)
        elif req == "Bd":
            if "-literal" in toks or "-unfilled" in toks:
                b.start_code()
        elif req == "Ed":
            b.end_code()
        elif req in ("Dl", "D1"):
            b.start_code()
            b.text(r.render(toks))
            b.end_code()
        elif req == "Nd":
            b.text("— " + " ".join(toks))
        elif req == "Nm" and not r.name and toks:
            r.name = toks[0]
            add_text(r.render([req, *toks]))
        elif req in _MDOC_CALLABLE:
            add_text(r.render([req, *toks]))
        # Dd/Os/Bk/Ek/… ignored
    b.end_code()
    b.flush()
    return r.name, section, b.blocks


# ----------------------------------------------------------------------------- entry


def read_man_text(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix == ".gz" or data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return data.decode("utf-8", errors="replace")


def parse_man(text: str, fallback_name: str = "") -> ParsedDocument:
    lines = text.replace("\r\n", "\n").split("\n")
    meaningful = [ln for ln in lines if ln.strip() and not ln.startswith(('.\\"', "'\\\""))]
    if len(meaningful) == 1 and meaningful[0].startswith(".so "):
        # alias page (".so man8/iptables.8"): the target is indexed under its own name
        return ParsedDocument(title=fallback_name, blocks=[], meta={"alias_of": meaningful[0][4:]})
    # join roff continuation lines ending with a lone backslash
    joined: list[str] = []
    for ln in lines:
        if joined and joined[-1].endswith("\\") and not joined[-1].endswith("\\\\"):
            joined[-1] = joined[-1][:-1] + ln
        else:
            joined.append(ln)
    is_mdoc = any(ln.startswith((".Dd", ".Dt", ".Sh ")) for ln in joined[:200])
    name, section, blocks = _parse_mdoc(joined) if is_mdoc else _parse_man(joined)
    name = name or fallback_name
    if name and name.isupper():
        name = name.lower()
    title = f"{name}({section})" if section else name
    # Use the NAME section line ("ss - another utility…") as the title when present.
    for idx, blk in enumerate(blocks):
        if blk.kind is BlockKind.HEADING and blk.text.lower() == "name" and idx + 1 < len(blocks):
            nxt = blocks[idx + 1]
            if nxt.kind is BlockKind.PARAGRAPH:
                desc = re.sub(r"^\S+(?:,\s*\S+)*\s*(?:\\?-|—|–)\s*", "", nxt.text).strip()
                if desc:
                    title = f"{title} — {desc}"
            break
    meta = {"man_name": name, "man_section": section}
    return ParsedDocument(title=title, blocks=blocks, meta=meta)
