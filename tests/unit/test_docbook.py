"""DocBook parser tests. Fixtures are original text written for this project."""

from __future__ import annotations

import pytest

from devopsllm.core.types import BlockKind
from devopsllm.ingestion.parsers.docbook import DocBookError, parse_docbook

CHAPTER = """<!-- fixture -->
<chapter id="demo-auth">
 <title>Demo Authentication</title>
 <indexterm><primary>ignored</primary></indexterm>
 <para>
  The <filename>demo_hba.conf</filename> file controls access &mdash; see
  <xref linkend="other"/>. Version &majorversion;.
  <programlisting>
host  all  all  10.0.0.0/8  scram-sha-256
  </programlisting>
  Trailing text after the listing.
 </para>
 <warning><para>Never use <literal>trust</literal> on a public interface.</para></warning>
 <sect1 id="demo-methods">
  <title>Methods</title>
  <variablelist>
   <varlistentry>
    <term><literal>scram-sha-256</literal></term>
    <listitem><para>Challenge-response password check.</para></listitem>
   </varlistentry>
  </variablelist>
  <table><title>Fields</title><tgroup cols="2">
   <thead><row><entry>Field</entry><entry>Meaning</entry></row></thead>
   <tbody><row><entry>type</entry><entry>connection type</entry></row></tbody>
  </tgroup></table>
 </sect1>
</chapter>
"""

REFENTRY = """<?xml version='1.0'?>
<!DOCTYPE refentry PUBLIC "-//OASIS//DTD DocBook XML V4.5//EN" "x.dtd" [
<!ENTITY % entities SYSTEM "custom-entities.ent" >
%entities;
]>
<refentry id="democtl">
  <refmeta><refentrytitle>democtl</refentrytitle><manvolnum>1</manvolnum></refmeta>
  <refnamediv><refname>democtl</refname><refpurpose>Control the demo service</refpurpose></refnamediv>
  <refsynopsisdiv>
    <cmdsynopsis>
      <command>democtl</command>
      <arg choice="opt" rep="repeat">OPTIONS</arg>
      <arg choice="req">COMMAND</arg>
    </cmdsynopsis>
  </refsynopsisdiv>
  <refsect1><title>Options</title>
    <variablelist>
      <varlistentry>
        <term><option>-f</option></term>
        <term><option>--follow</option></term>
        <listitem><para>Keep printing new entries. See
        <citerefentry><refentrytitle>demo.conf</refentrytitle><manvolnum>5</manvolnum></citerefentry>.</para></listitem>
      </varlistentry>
    </variablelist>
  </refsect1>
</refentry>
"""


def test_chapter() -> None:
    doc = parse_docbook(CHAPTER, entities={"majorversion": "19"})
    assert doc.title == "Demo Authentication"
    assert doc.meta["id"] == "demo-auth"
    kinds = [b.kind for b in doc.blocks]
    assert kinds[:4] == [
        BlockKind.PARAGRAPH,
        BlockKind.CODE,
        BlockKind.PARAGRAPH,
        BlockKind.ADMONITION,
    ]
    assert "`demo_hba.conf`" in doc.blocks[0].text and "—" in doc.blocks[0].text
    assert "Version 19." in doc.blocks[0].text
    assert doc.blocks[1].text == "```\nhost  all  all  10.0.0.0/8  scram-sha-256\n```"
    assert doc.blocks[3].admonition == "warning" and "`trust`" in doc.blocks[3].text
    assert any(b.kind is BlockKind.HEADING and b.text == "Methods" for b in doc.blocks)
    defs = [b.text for b in doc.blocks if b.kind is BlockKind.DEFINITION]
    assert defs == ["`scram-sha-256`\n    Challenge-response password check."]
    table = next(b.text for b in doc.blocks if b.kind is BlockKind.TABLE)
    assert table.splitlines()[0] == "| Field | Meaning |" and "| type | connection type |" in table
    assert not any("ignored" in b.text for b in doc.blocks)


def test_refentry_with_doctype() -> None:
    doc = parse_docbook(REFENTRY)
    assert doc.title == "democtl(1) — Control the demo service"
    assert doc.meta["man_section"] == "1"
    syn = next(b.text for b in doc.blocks if b.kind is BlockKind.CODE)
    assert syn == "```\ndemoctl [OPTIONS...] {COMMAND}\n```"
    opt = next(b.text for b in doc.blocks if b.kind is BlockKind.DEFINITION)
    assert opt.startswith("`-f`\n`--follow`\n") and "demo.conf(5)" in opt


def test_entity_declarations_rejected() -> None:
    bomb = '<!ENTITY a "aaaa"><para>&a;</para>'
    with pytest.raises(DocBookError):
        parse_docbook(bomb)


def test_unknown_entities_are_inert() -> None:
    doc = parse_docbook("<para>Signal &KILL_SIGNAL; and &lt;tag&gt;</para>")
    assert doc.blocks[0].text == "Signal KILL_SIGNAL and <tag>"
