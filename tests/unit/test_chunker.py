from __future__ import annotations

import random

import pytest

from devopsllm.core.types import Block, BlockKind, ChunkType, ParsedDocument
from devopsllm.ingestion.chunker import (
    ChunkerConfig,
    approx_tokens,
    chunk_document,
    command_argv0,
    extract_commands,
)
from devopsllm.ingestion.parsers.markdown import parse_markdown


def _chunk(md: str, path: str = "docs/x.md", flavor: str = "plain", **kw):
    return chunk_document(
        parse_markdown(md, flavor),
        doc_id="src:x",
        doc_path=path,
        source_name="Demo Docs",
        software="demo",
        version="1.0",
        **kw,
    )


def test_context_header_and_heading_path() -> None:
    chunks = _chunk("# Networking\n\n## Bridge\n\n" + "Bridge text. " * 40 + "\n")
    assert chunks[0].heading_path == ["Networking", "Bridge"]
    assert chunks[0].context_header == "Demo Docs › Networking › Bridge (demo 1.0)"
    assert chunks[0].index_text.startswith(chunks[0].context_header)


@pytest.mark.parametrize("seed", range(25))
def test_code_blocks_are_never_split(seed: int) -> None:
    """Property: every fenced block up to `atomic_max_tokens` appears intact in exactly one
    chunk; larger blocks are split into valid re-fenced pieces whose lines reconstruct the
    original exactly, in order."""
    rng = random.Random(seed)
    cfg = ChunkerConfig(target_tokens=120, max_tokens=200, atomic_max_tokens=300)
    parts = ["# Title"]
    blocks = []
    for i in range(rng.randint(3, 12)):
        if rng.random() < 0.3:
            parts.append(f"## Section {i}")
        parts.append(" ".join(f"word{rng.randint(0, 999)}" for _ in range(rng.randint(5, 300))))
        n = rng.choice([1, 3, 40, 400])
        code = "```bash\n" + "\n".join(f"echo line-{seed}-{i}-{j}" for j in range(n)) + "\n```"
        blocks.append(code)
        parts.append(code)
    chunks = _chunk("\n\n".join(parts), cfg=cfg)
    for code in blocks:
        if approx_tokens(code) <= cfg.atomic_max_tokens:
            assert sum(code in c.text for c in chunks) == 1, "code block split or duplicated"
        else:
            body = code.split("\n")[1:-1]
            prefix = body[0].rsplit("-", 1)[0] + "-"
            got = [
                ln
                for c in chunks
                for ln in c.text.split("\n")
                if ln.startswith(prefix) and ln.rsplit("-", 1)[0] + "-" == prefix
            ]
            assert got == body


def test_oversized_table_repeats_header() -> None:
    header = "| Field | Description |\n|---|---|"
    rows = "\n".join(
        f"| opt{i} | Description of option {i} " + "word " * 20 + "|" for i in range(200)
    )
    chunks = _chunk(f"# Options\n\n{header}\n{rows}\n")
    assert len(chunks) > 1
    assert all(header in c.text for c in chunks)
    assert all(c.token_count < 1400 for c in chunks)
    found = [ln for c in chunks for ln in c.text.split("\n") if ln.startswith("| opt")]
    assert len(found) == 200  # no row lost or duplicated
    assert chunks[1].text.startswith("(continued)")


def test_oversized_yaml_splits_at_top_level_keys() -> None:
    sections = []
    for k in range(30):
        comments = "\n".join(f"  # comment {j} " + "x " * 10 for j in range(12))
        sections.append(f"key{k}:\n{comments}")
    code = "```yaml\n" + "\n".join(sections) + "\n```"
    chunks = _chunk(f"# Config\n\n{code}\n")
    assert len(chunks) > 1
    for c in chunks:
        fenced = c.text.split("```yaml\n", 1)[1]
        assert fenced.startswith("key")  # each piece starts at a top-level key
        assert c.text.rstrip().endswith("```")


def test_intro_paragraph_travels_with_code() -> None:
    md = (
        "# T\n\n"
        + "Filler sentence here. " * 60
        + "\n\nRun this to list sockets:\n\n```\nss -lntp\n```\n"
    )
    chunks = _chunk(md, cfg=ChunkerConfig(target_tokens=80, max_tokens=200))
    holder = next(c for c in chunks if "ss -lntp" in c.text)
    assert "Run this to list sockets:" in holder.text


def test_tiny_section_merges_into_previous() -> None:
    md = "# T\n\n## A\n\n" + "Alpha text. " * 30 + "\n\n## B\n\nTiny.\n"
    chunks = _chunk(md)
    assert len(chunks) == 1 and "**B**" in chunks[0].text and "Tiny." in chunks[0].text


def test_oversized_paragraph_is_split() -> None:
    md = "# T\n\n" + " ".join(f"Sentence number {i} is here." for i in range(400)) + "\n"
    chunks = _chunk(md, cfg=ChunkerConfig(target_tokens=100, max_tokens=150))
    assert len(chunks) > 3
    assert all(c.token_count <= 150 + approx_tokens(c.context_header) + 30 for c in chunks)


@pytest.mark.parametrize(
    ("code", "lang", "expected"),
    [
        ("$ sudo ss -lntp\nState  Recv-Q\nLISTEN 0", "console", ["sudo ss -lntp"]),
        ("docker run \\\n  -p 80:80 \\\n  nginx", "bash", ["docker run -p 80:80 nginx"]),
        ("# comment\nkubectl get pods\n", "shell", ["kubectl get pods"]),
        ("apiVersion: v1\nkind: Pod", "yaml", []),
        (
            "$ systemctl status nginx\n$ journalctl -u nginx",
            "",
            ["systemctl status nginx", "journalctl -u nginx"],
        ),
    ],
)
def test_extract_commands(code: str, lang: str, expected: list[str]) -> None:
    block = Block(BlockKind.CODE, f"```{lang}\n{code}\n```", lang=lang)
    assert extract_commands(block) == expected


def test_argv0() -> None:
    assert command_argv0("sudo FOO=1 /usr/sbin/ss -lntp") == "ss"
    assert command_argv0("env LANG=C ls") == "ls"


def test_chunk_metadata() -> None:
    md = "# Debugging Pods\n\n> [!WARNING]\n> Deleting is permanent.\n\n```console\n$ sudo kubectl delete pod x\n```\n"
    c = _chunk(md, path="docs/tasks/debug/pods.md")[0]
    assert c.chunk_type is ChunkType.TROUBLESHOOTING
    assert c.has_warning and c.requires_root
    assert c.commands == ["sudo kubectl delete pod x"]
    assert c.code_langs == ["console"]


def test_man_classification() -> None:
    doc = ParsedDocument(
        title="sshd_config(5)",
        blocks=[
            Block(BlockKind.HEADING, "Description", level=2),
            Block(BlockKind.DEFINITION, "PermitRootLogin\n    Whether root can log in."),
        ],
        meta={"man_section": "5"},
    )
    c = chunk_document(
        doc,
        doc_id="m:sshd_config",
        doc_path="sshd_config.5",
        source_name="OpenSSH",
        software="openssh",
        version="latest",
        is_man=True,
    )[0]
    assert c.chunk_type is ChunkType.CONFIG_REFERENCE
    assert c.context_header == "OpenSSH › sshd_config(5) › Description (openssh)"


def test_stable_ids() -> None:
    md = "# T\n\n" + "Para. " * 300
    a = [c.chunk_id for c in _chunk(md)]
    b = [c.chunk_id for c in _chunk(md)]
    assert a == b and a[0] == "src:x#0"


def test_console_output_rows_are_not_commands() -> None:
    code = (
        "kubectl get pods -A\n"
        "NAMESPACE   NAME   READY   STATUS             RESTARTS   AGE\n"
        "default     web    0/1     CrashLoopBackOff   200        2d9h\n"
    )
    block = Block(BlockKind.CODE, f"```console\n{code}```", lang="console")
    assert extract_commands(block) == ["kubectl get pods -A"]
