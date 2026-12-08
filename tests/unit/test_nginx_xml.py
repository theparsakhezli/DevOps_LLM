"""nginx.org XML parser tests. Fixture is original text written for this project."""

from __future__ import annotations

from devopsllm.core.types import BlockKind
from devopsllm.ingestion.parsers.nginx_xml import parse_nginx_xml

MODULE = """<?xml version="1.0"?>
<!DOCTYPE module SYSTEM "../../../../dtd/module.dtd">
<module name="Module ngx_demo_module" link="/en/docs/http/ngx_demo_module.html" lang="en">
<section id="summary">
<para>The <literal>ngx_demo_module</literal> module forwards requests.</para>
</section>
<section id="directives" name="Directives">
<directive name="demo_pass">
<syntax><value>URL</value></syntax>
<default/>
<context>location</context>
<context>if in location</context>
<para>
Sets the address, for example:
<example>
demo_pass http://127.0.0.1:8000;
</example>
Variables such as <var>$host</var> are allowed.
</para>
<para>
Parameters:
<list type="tag">
<tag-name><literal>backup</literal></tag-name>
<tag-desc>marks the server as a backup.</tag-desc>
</list>
</para>
<para><note>Requires &ldquo;demo&rdquo; support.</note></para>
</directive>
<directive name="demo_buffering">
<syntax><literal>on</literal> | <literal>off</literal></syntax>
<default>on</default>
<context>http</context>
<appeared-in>1.2.3</appeared-in>
</directive>
</section>
</module>
"""


def test_module_and_directives() -> None:
    doc = parse_nginx_xml(MODULE)
    assert doc.title == "Module ngx_demo_module"
    assert doc.meta["link"] == "/en/docs/http/ngx_demo_module.html"
    headings = [(b.text, b.level) for b in doc.blocks if b.kind is BlockKind.HEADING]
    assert headings == [("Directives", 2), ("demo_pass", 3), ("demo_buffering", 3)]
    texts = [b.text for b in doc.blocks]
    assert (
        "**Syntax:** `demo_pass URL;`  \n**Default:** —  \n**Context:** location, if in location"
        in texts
    )
    assert any(
        t.startswith("**Syntax:** `demo_buffering on | off;`")
        and "**Default:** `demo_buffering on;`" in t
        and "**Appeared in:** 1.2.3" in t
        for t in texts
    )
    assert "```nginx\ndemo_pass http://127.0.0.1:8000;\n```" in texts
    assert "Variables such as `$host` are allowed." in texts
    assert "`backup`\n    marks the server as a backup." in texts
    note = next(b for b in doc.blocks if b.kind is BlockKind.ADMONITION)
    assert 'Requires "demo" support.' in note.text  # &ldquo;/&rdquo; → plain quotes (searchable)
