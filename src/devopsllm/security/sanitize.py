"""Terminal output sanitising (security-model §2, threat T13).

Document and model text is untrusted. Before printing it to a TTY we remove escape
sequences (ANSI CSI, OSC — e.g. OSC 8 hyperlink spoofing, OSC 52 clipboard writes), other
C0/C1 control characters, and bidi/zero-width characters that can disguise text.
"""

from __future__ import annotations

import re

_ESCAPES = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?"  # OSC ... BEL / ST
    r"|\x1b\[[0-?]*[ -/]*[@-~]"  # CSI
    r"|\x1b[@-Z\\-_]"  # other 2-byte escapes
    r"|\x9b[0-?]*[ -/]*[@-~]"  # 8-bit CSI
)
_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
# Built from code points so this source file itself contains no invisible characters
# (bandit B613 / "Trojan Source").
_INVISIBLE_RANGES = (
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x2064),
    (0x2066, 0x2069),
    (0xFEFF, 0xFEFF),
)
_INVISIBLE = re.compile("[" + "".join(f"{chr(a)}-{chr(b)}" for a, b in _INVISIBLE_RANGES) + "]")


_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]*)[^)]*\)")
_MD_LINK = re.compile(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)[^)]*\)")
_HTML_TAG = re.compile(
    r"<\s*/?\s*(img|iframe|script|style|object|embed|link|meta|svg|video|audio|"
    r"form|input|a)\b[^>]*>",
    re.I,
)


def for_markdown(text: str, allowed_urls: set[str]) -> str:
    """Make model text safe to render in a web chat UI (threat T14).

    * images are removed (a remote image URL can exfiltrate data when the browser loads it);
    * links are kept only when they point at a cited source; otherwise only their text stays;
    * active/embedding HTML tags are removed; control characters are stripped.
    """
    text = for_terminal(text)
    text = _MD_IMAGE.sub(lambda m: f"[image removed: {m.group(1)}]" if m.group(1) else "", text)
    text = _MD_LINK.sub(lambda m: m.group(0) if m.group(2) in allowed_urls else m.group(1), text)
    return _HTML_TAG.sub("", text)


def for_terminal(text: str) -> str:
    """Strip escape sequences, control characters (keeping \\n and \\t) and bidi/zero-width
    characters."""
    text = _ESCAPES.sub("", text)
    text = _CONTROLS.sub("", text)
    return _INVISIBLE.sub("", text)
