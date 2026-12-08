"""Render a validated Answer as Markdown for chat UIs (Open WebUI and any OpenAI client).

Risk banners, provenance tags and the sources list are produced here from the validated
Answer, never by the model, and all model text passes through the web sanitiser.
"""

from __future__ import annotations

from devopsllm.answer.service import Answer
from devopsllm.security.sanitize import for_markdown

_RISK_ICON = {0: "🟢", 1: "🟡", 2: "🔴", 3: "⛔"}


def render_markdown(ans: Answer) -> str:
    allowed = {h.url for h in ans.sources if h.url}
    out: list[str] = [for_markdown(ans.text, allowed).strip()]

    if ans.commands:
        out.append("\n**Commands**")
        for c in ans.commands:
            r = c.risk
            fence = "````" if "```" in c.command else "```"
            out.append(f"{fence}bash\n{for_markdown(c.command, set())}\n{fence}")
            prov = (
                "✅ documented"
                if c.provenance == "documentation"
                else "❓ model inference — verify before running"
            )
            src = f" ({c.source})" if c.source else ""
            flags = f" · {', '.join(sorted(r.flags))}" if r.flags else ""
            out.append(
                f"{_RISK_ICON[r.level]} **{r.label}**{flags} · {prov}{src} — "
                f"{for_markdown(c.purpose, set())}"
            )
            if r.level >= 2 or (r.flags - {"privileged"}):
                reasons = "; ".join(dict.fromkeys(r.reasons))
                line = f"> ⚠️ {reasons}"
                if r.safer:
                    line += f"  \n> Safer: {for_markdown(r.safer, set())}"
                out.append(line)

    for w in ans.warnings:
        out.append(f"> ⚠️ {for_markdown(w, set())}")

    if ans.sources:
        out.append("\n**Sources**")
        for i, h in enumerate(ans.sources, 1):
            sid = f"S{i}"
            mark = " *(cited)*" if sid in ans.cited else ""
            title = h.heading_path.replace("[", "(").replace("]", ")")
            link = f"[{title}]({h.url})" if h.url else title
            ver = "" if h.version in ("latest", "local") else f" {h.version}"
            out.append(f"{i}. [{sid}] {link} — {h.source_id}{ver}{mark}")

    where = (
        "processed locally — nothing left this machine"
        if ans.local_model
        else "⚠️ sent to a remote endpoint"
    )
    out.append(f"\n*Confidence: {ans.confidence} · {ans.model} · {where}*")
    return "\n\n".join(out)
