from __future__ import annotations

from devopsllm.core.types import BlockKind
from devopsllm.ingestion.parsers.markdown import (
    clean_hugo,
    clean_mkdocs,
    parse_markdown,
    split_front_matter,
    tldr_command,
)

CODE = """```bash
docker network create \\
  --driver bridge \\
  my-net   # comment kept verbatim
```"""


def test_front_matter_yaml_and_toml() -> None:
    meta, body = split_front_matter('---\ntitle: "Bridge driver"\naliases:\n  - /x/\n---\n\nBody\n')
    assert meta["title"] == "Bridge driver"
    assert "aliases" not in meta or meta["aliases"] == ""
    assert body.startswith("Body")
    meta, body = split_front_matter('+++\ntitle = "T"\n+++\nB')
    assert meta == {"title": "T"} and body == "B"


def test_code_block_preserved_byte_for_byte() -> None:
    doc = parse_markdown(f"# T\n\nIntro.\n\n{CODE}\n\nAfter.\n")
    code = [b for b in doc.blocks if b.kind is BlockKind.CODE]
    assert len(code) == 1
    assert code[0].text == CODE
    assert code[0].lang == "bash"


def test_blocks_and_title() -> None:
    md = "---\ntitle: Front\n---\n# Heading One\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- x\n- y\n"
    doc = parse_markdown(md)
    assert doc.title == "Front"
    kinds = [b.kind for b in doc.blocks]
    assert kinds == [BlockKind.HEADING, BlockKind.TABLE, BlockKind.LIST]


def test_gfm_alert_is_admonition() -> None:
    doc = parse_markdown("> [!WARNING]\n> This deletes data.\n")
    assert doc.blocks[0].kind is BlockKind.ADMONITION
    assert doc.blocks[0].admonition == "warning"


def test_hugo_shortcodes() -> None:
    body = (
        'A {{< glossary_tooltip text="Pod" term_id="pod" >}} runs.\n'
        "{{< note >}}\nBe careful.\n{{< /note >}}\n"
        '{{< feature-state for_k8s_version="v1.30" state="stable" >}}\n'
        "Version {{< skew currentVersion >}}.\n"
        '{{% code_sample file="pods/simple.yaml" %}}\n'
        "{{< unknown-thing >}}inner{{< /unknown-thing >}}\n"
    )
    out = clean_hugo(
        body,
        params={"currentVersion": "1.37"},
        resolve=lambda f: "apiVersion: v1\nkind: Pod\n" if f == "pods/simple.yaml" else None,
    )
    assert "A Pod runs." in out
    assert "**Note:**" in out
    assert "`v1.30 [stable]`" in out
    assert "Version 1.37." in out
    assert "```yaml\n# pods/simple.yaml\napiVersion: v1\nkind: Pod\n```" in out
    assert "inner" in out and "{{" not in out


def test_hugo_note_becomes_admonition_block() -> None:
    doc = parse_markdown("{{< warning >}}\nThis is destructive.\n{{< /warning >}}\n", "hugo")
    adm = [b for b in doc.blocks if b.kind is BlockKind.ADMONITION]
    assert adm and adm[0].admonition == "warning"


def test_tldr_page() -> None:
    page = (
        "# ss\n\n> Utility to investigate sockets.\n\n- Show listening TCP sockets:\n\n"
        "`ss {{[-lt|--listening --tcp]}} src :{{8080}}`\n"
    )
    doc = parse_markdown(page, "tldr")
    code = [b for b in doc.blocks if b.kind is BlockKind.CODE]
    assert code[0].text == "```sh\nss -lt src :<8080>\n```"
    assert tldr_command("ls {{path/to/dir}}") == "ls <path/to/dir>"


def test_docusaurus_admonition_and_imports() -> None:
    doc = parse_markdown(
        "import Tabs from '@theme/Tabs';\n\n:::warning\nCareful\n:::\n", "docusaurus"
    )
    assert doc.blocks[0].kind is BlockKind.ADMONITION
    assert "import" not in doc.blocks[0].text


def test_docusaurus_raw_loader_codeblock_and_tabs() -> None:
    mdx = (
        "import CodeBlock from '@theme/CodeBlock';\n"
        "import Main from '!!raw-loader!./examples/main.tf'\n\n"
        '# Testing\n\n<Tabs>\n    <TabItem label={"main.tf"} value={"m"}>\n'
        '        <CodeBlock language="hcl">{Main}</CodeBlock>\n    </TabItem>\n'
        '    <TabItem value="x" label="Notes">\n        Indented prose stays prose.\n'
        "    </TabItem>\n</Tabs>\n"
    )
    files = {"./examples/main.tf": 'resource "null_resource" "x" {}\n'}
    doc = parse_markdown(mdx, "docusaurus", resolve=files.get)
    code = [b for b in doc.blocks if b.kind is BlockKind.CODE]
    assert [c.text for c in code] == ['```hcl\nresource "null_resource" "x" {}\n```']
    texts = [b.text for b in doc.blocks]
    assert "**main.tf:**" in texts and "**Notes:**" in texts
    assert "Indented prose stays prose." in texts
    assert not any("<Tab" in t or "import" in t for t in texts)


def test_mkdocs_admonition_keeps_code_top_level() -> None:
    src = '!!! warning "Exposed dashboard"\n\n    Do not expose it.\n\n    ```bash\n    traefik --api.insecure=true\n    ```\n\nNext para.\n'
    cleaned = clean_mkdocs(src)
    assert "**Warning:** Exposed dashboard" in cleaned
    doc = parse_markdown(src, "mkdocs")
    code = [b for b in doc.blocks if b.kind is BlockKind.CODE]
    assert code and code[0].text == "```bash\ntraefik --api.insecure=true\n```"
    assert any("Next para." in b.text for b in doc.blocks)


def test_html_comments_removed() -> None:
    doc = parse_markdown("<!-- overview -->\n\nReal text.\n")
    assert [b.text for b in doc.blocks] == ["Real text."]


def test_heading_attributes_stripped() -> None:
    doc = parse_markdown("## Container restarts {#restart-policy}\n\nText.\n")
    assert doc.blocks[0].text == "Container restarts"
