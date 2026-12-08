"""Parsers convert raw source files into the normalised ParsedDocument block list."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from devopsllm.core.types import ParsedDocument
from devopsllm.ingestion.parsers.docbook import parse_docbook
from devopsllm.ingestion.parsers.man import parse_man, read_man_text
from devopsllm.ingestion.parsers.markdown import Resolver, parse_markdown
from devopsllm.ingestion.parsers.nginx_xml import parse_nginx_xml
from devopsllm.ingestion.registry import SourceSpec

# Bump when parsing/chunking output changes, so unchanged files are re-processed.
# 3: Docusaurus <Tabs>/<CodeBlock> raw-loader inlining; DocBook parser.
# 4: heading {#anchor} attributes stripped; console output rows not taken as commands.
PARSER_VERSION = "4"


def read_source_text(spec: SourceSpec, path: Path) -> str:
    if spec.parser == "man":
        return read_man_text(path)
    return path.read_text(encoding="utf-8", errors="replace")


def parse_file(
    spec: SourceSpec,
    rel_path: str,
    text: str,
    resolve: Resolver | None = None,
    params: dict[str, str] | None = None,
) -> ParsedDocument:
    stem = PurePosixPath(rel_path).name.removesuffix(".gz")
    if spec.parser == "man":
        return parse_man(text, fallback_name=stem.split(".")[0])
    if params is None:
        params = {str(k): str(v) for k, v in dict(spec.options.get("params", {})).items()}
    if spec.parser == "docbook":
        return parse_docbook(text, entities=params, fallback_title=stem.rsplit(".", 1)[0])
    if spec.parser == "nginx-xml":
        return parse_nginx_xml(text, fallback_title=stem.rsplit(".", 1)[0])
    return parse_markdown(
        text,
        spec.flavor,
        params=params,
        resolve=resolve,
        fallback_title=stem.rsplit(".", 1)[0].replace("-", " ").replace("_", " "),
    )
