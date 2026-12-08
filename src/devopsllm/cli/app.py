"""devopsllm command-line interface (ADR-007).

Phase 1 commands: version, sources, ingest, update, knowledge.
Retrieval/answer commands (search, ask, explain, troubleshoot, source, doctor) arrive in
Phases 2–5; they are deliberately not stubbed here.
"""

from __future__ import annotations

import json
import sys
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from devopsllm import __version__
from devopsllm.core.config import Settings, is_offline

app = typer.Typer(
    name="devopsllm",
    help="Local-first DevOps knowledge assistant.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console(stderr=True)
out = Console()

EXIT_USAGE = 2


def _settings() -> Settings:
    return Settings.load()


def _registry(settings: Settings):  # type: ignore[no-untyped-def]
    from devopsllm.ingestion.registry import RegistryError, load_registry

    try:
        return load_registry(settings.source_dirs)
    except RegistryError as e:
        console.print(f"[red]source registry error:[/red] {e}")
        raise typer.Exit(EXIT_USAGE) from e


@app.command()
def version(as_json: Annotated[bool, typer.Option("--json", help="JSON output")] = False) -> None:
    """Show version information."""
    from devopsllm.parsers_version import versions

    info = {"devopsllm": __version__, **versions()}
    if as_json:
        out.print_json(json.dumps(info))
    else:
        for k, v in info.items():
            out.print(f"{k}: {v}")


@app.command()
def sources(as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """List known knowledge sources, their licences and ingestion state."""
    from devopsllm.store.db import KnowledgeStore

    settings = _settings()
    reg = _registry(settings)
    state = {}
    if settings.db_path.exists():
        store = KnowledgeStore(settings.db_path)
        state = {s.source_id: s for s in store.list_sources()}
        store.close()
    rows = []
    for sid, spec in sorted(reg.items()):
        st = state.get(sid)
        rows.append(
            {
                "id": sid,
                "name": spec.name,
                "license": spec.license.spdx,
                "redistributable": spec.license.redistributable,
                "local_only": spec.local_only,
                "ref": st.ref if st else None,
                "documents": st.doc_count if st else 0,
                "chunks": st.chunk_count if st else 0,
                "fetched_at": st.fetched_at if st else None,
            }
        )
    if as_json:
        out.print_json(json.dumps(rows))
        return
    t = Table(title="Knowledge sources")
    for col in ("id", "license", "redistributable", "ref", "documents", "chunks"):
        t.add_column(col)
    for r in rows:
        t.add_row(
            str(r["id"]),
            str(r["license"]),
            "local-only" if r["local_only"] else ("yes" if r["redistributable"] else "no"),
            (str(r["ref"])[:12] if r["ref"] else "—"),
            str(r["documents"]),
            str(r["chunks"]),
        )
    out.print(t)


def _run_ingest(
    source: list[str] | None,
    all_sources: bool,
    update: bool,
    no_embed: bool,
    embedding_model: str | None,
    as_json: bool,
) -> None:
    from devopsllm.embeddings.catalog import DEFAULT_EMBEDDING_MODEL, EMBEDDING_MODELS
    from devopsllm.ingestion.pipeline import run_ingest
    from devopsllm.store.db import KnowledgeStore

    settings = _settings()
    reg = _registry(settings)
    if source and all_sources:
        console.print("[red]use either --source or --all, not both[/red]")
        raise typer.Exit(EXIT_USAGE)
    if source:
        unknown = [s for s in source if s not in reg]
        if unknown:
            console.print(
                f"[red]unknown source(s):[/red] {', '.join(unknown)}. "
                f"Known: {', '.join(sorted(reg))}"
            )
            raise typer.Exit(EXIT_USAGE)
        specs = [reg[s] for s in source]
    else:
        specs = [reg[s] for s in sorted(reg)]
    if update and is_offline():
        console.print("[red]`update` needs network access but DEVOPSLLM_OFFLINE is set[/red]")
        raise typer.Exit(EXIT_USAGE)

    embedder = None
    if not no_embed:
        model_id = embedding_model
        if model_id is None and settings.db_path.exists():
            store = KnowledgeStore(settings.db_path)
            existing = store.get_meta("embedding_model")
            store.close()
            if existing:
                model_id = existing.split("@", 1)[0]
        model_id = model_id or DEFAULT_EMBEDDING_MODEL
        if model_id not in EMBEDDING_MODELS:
            console.print(
                f"[red]unknown embedding model {model_id!r}[/red]; "
                f"known: {', '.join(EMBEDDING_MODELS)}"
            )
            raise typer.Exit(EXIT_USAGE)
        from devopsllm.embeddings.onnx import OnnxEmbedder

        console.print(f"loading embedding model [bold]{model_id}[/bold] …")
        embedder = OnnxEmbedder(EMBEDDING_MODELS[model_id], settings.models_dir)

    report = run_ingest(
        settings,
        specs,
        reg,
        update=update,
        embedder=embedder,
        log=lambda m: console.print(m, highlight=False),
    )
    if as_json:
        out.print_json(json.dumps(report.to_dict()))
        return
    t = Table(title="Ingest report" + (" (update)" if update else ""))
    for col in (
        "source",
        "ref",
        "files",
        "added",
        "changed",
        "unchanged",
        "removed",
        "chunks",
        "errors",
    ):
        t.add_column(col)
    for s in report.sources:
        if s.skipped:
            t.add_row(s.source_id, "skipped", s.skipped, "", "", "", "", "", "")
            continue
        moved = "" if s.previous_ref in (None, s.ref) else f" (was {s.previous_ref[:8]})"
        t.add_row(
            s.source_id,
            s.ref[:12] + moved,
            str(s.files),
            str(s.added),
            str(s.changed),
            str(s.unchanged),
            str(s.removed),
            str(s.chunks_written),
            str(len(s.errors)),
        )
    out.print(t)
    out.print(
        f"duplicates marked: {report.duplicate_chunks} · newly embedded: {report.embedded} · "
        f"vectors in index: {report.vectors} · {report.seconds:.1f}s"
    )
    errs = [(s.source_id, e) for s in report.sources for e in s.errors]
    for sid, e in errs[:10]:
        console.print(f"[yellow]{sid}:[/yellow] {e}", highlight=False)
    if len(errs) > 10:
        console.print(f"… and {len(errs) - 10} more errors (use --json for all)")


@app.command()
def ingest(
    source: Annotated[
        list[str] | None, typer.Option("--source", "-s", help="Source id (repeatable)")
    ] = None,
    all_sources: Annotated[bool, typer.Option("--all", help="All registered sources")] = False,
    no_embed: Annotated[
        bool, typer.Option("--no-embed", help="Skip embedding/vector index")
    ] = False,
    embedding_model: Annotated[str | None, typer.Option("--embedding-model")] = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Build or refresh the local knowledge base at the revisions pinned in knowledge.lock
    (the latest revision for sources not yet locked). With no options, ingests all sources."""
    _run_ingest(source, all_sources, False, no_embed, embedding_model, as_json)


@app.command()
def update(
    source: Annotated[list[str] | None, typer.Option("--source", "-s")] = None,
    no_embed: Annotated[bool, typer.Option("--no-embed")] = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Fetch the latest upstream revision of sources, re-process only what changed, and
    move the pins in knowledge.lock."""
    _run_ingest(source, False, True, no_embed, None, as_json)


@app.command()
def knowledge(as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """Show knowledge-base statistics."""
    from devopsllm.store.db import KnowledgeStore

    settings = _settings()
    if not settings.db_path.exists():
        console.print("no knowledge base yet — run `devopsllm ingest`")
        raise typer.Exit(1)
    store = KnowledgeStore(settings.db_path)
    info: dict[str, object] = {
        **store.stats(),
        "embedding_model": store.get_meta("embedding_model"),
        "built_at": store.get_meta("built_at"),
        "path": str(settings.db_path),
    }
    store.close()
    if as_json:
        out.print_json(json.dumps(info))
    else:
        for k, v in info.items():
            out.print(f"{k}: {v}")


def main() -> None:
    try:
        app()
    except KeyboardInterrupt:
        console.print("interrupted")
        sys.exit(130)


if __name__ == "__main__":
    main()
