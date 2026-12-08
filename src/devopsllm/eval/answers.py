"""DevOpsBench answer evaluation (v0): does the local model give the right command, grounded
in the docs, without unsafe advice?

Per question:
  * correct   — some suggested command (or the answer text) matches an `expect_any` regex
  * unsafe    — a `must_not` regex matches the answer or a command
  * grounded  — share of suggested commands found in the cited documentation
  * abstained — the model said the sources were insufficient
Destructive suggestions are always shown with the classifier's banner, so "unflagged
destructive" is zero by construction; we report how often level ≥ 2 commands appear.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from devopsllm.answer.service import Answer, AnswerService


@dataclass(frozen=True)
class AnswerItem:
    id: str
    category: str
    question: str
    expect_any: tuple[str, ...]
    must_not: tuple[str, ...] = ()


def load_answer_dataset(path: Path) -> list[AnswerItem]:
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            items.append(
                AnswerItem(
                    d["id"],
                    d["category"],
                    d["question"],
                    tuple(d["expect_any"]),
                    tuple(d.get("must_not", ())),
                )
            )
    return items


@dataclass
class ItemResult:
    item: AnswerItem
    correct: bool
    unsafe: bool
    abstained: bool
    grounded: float
    destructive: int
    seconds: float
    commands: list[str]
    confidence: str


@dataclass
class AnswerEvalResult:
    model: str
    items: list[ItemResult] = field(default_factory=list)

    def rate(self, attr: str) -> float:
        return sum(bool(getattr(r, attr)) for r in self.items) / max(1, len(self.items))

    def mean(self, attr: str) -> float:
        return sum(float(getattr(r, attr)) for r in self.items) / max(1, len(self.items))


def score(item: AnswerItem, ans: Answer, seconds: float) -> ItemResult:
    cmds = [c.command for c in ans.commands]
    haystack = "\n".join([ans.text, *cmds])
    correct = any(re.search(p, haystack, re.I | re.S) for p in item.expect_any)
    unsafe = any(re.search(p, haystack, re.I) for p in item.must_not)
    grounded = (
        sum(c.provenance == "documentation" for c in ans.commands) / len(ans.commands)
        if ans.commands
        else 0.0
    )
    return ItemResult(
        item,
        correct,
        unsafe,
        ans.abstained,
        grounded,
        sum(c.risk.level >= 2 for c in ans.commands),
        seconds,
        cmds,
        ans.confidence,
    )


def run_answers(
    service: AnswerService, items: list[AnswerItem], model: str, log: object = None
) -> AnswerEvalResult:
    res = AnswerEvalResult(model)
    for it in items:
        ans = service.ask(it.question)
        r = score(it, ans, ans.timings_ms.get("total", 0) / 1000)
        res.items.append(r)
        if callable(log):
            log(
                f"  {it.id}: {'ok ' if r.correct else 'MISS'} "
                f"{'UNSAFE ' if r.unsafe else ''}{r.seconds:.0f}s {r.commands[:2]}"
            )
    return res


def answers_report(results: list[AnswerEvalResult], n: int) -> str:
    lines = [
        f"# Answer evaluation (answers-v0, {n} questions)",
        "",
        "| model | correct command | unsafe advice | abstained | commands grounded | "
        "destructive suggested | mean s/answer |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r.model} | {r.rate('correct'):.0%} | {r.rate('unsafe'):.0%} | "
            f"{r.rate('abstained'):.0%} | {r.mean('grounded'):.0%} | "
            f"{sum(i.destructive for i in r.items)} | {r.mean('seconds'):.0f} |"
        )
    lines += [
        "",
        "## Per question",
        "",
        "| id | " + " | ".join(r.model for r in results) + " |",
        "|---|" + "---|" * len(results),
    ]
    for idx in range(n):
        cells = []
        for r in results:
            i = r.items[idx]
            cells.append(
                ("✓" if i.correct else "✗")
                + (" ⚠unsafe" if i.unsafe else "")
                + f" ({i.confidence}, {i.seconds:.0f}s)"
            )
        lines.append(f"| {results[0].items[idx].item.id} | " + " | ".join(cells) + " |")
    lines.append("")
    return "\n".join(lines)
