"""devopsllm command-line interface (ADR-007).

Phase 1 commands: version, sources, ingest, update, knowledge.
Retrieval/answer commands (search, ask, explain, troubleshoot, source, doctor) arrive in
Phases 2–5; they are deliberately not stubbed here.
"""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Annotated

import typer
from rich.console import Console
from rich.table import Table

from devopsllm import __version__
from devopsllm.core.config import Settings, is_offline

if TYPE_CHECKING:
    from devopsllm.answer.service import Answer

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
    assume_yes: bool = False,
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

    console.print(f"knowledge base: [bold]{settings.home}[/bold]", highlight=False)
    if not settings.db_path.exists():
        # A first build is long: make sure it is intended (e.g. not a missing DEVOPSLLM_HOME).
        console.print(
            "[yellow]No knowledge base here yet.[/yellow] A first build downloads the "
            "documentation sources and embeds tens of thousands of chunks on the CPU: "
            "expect [bold]1–3 hours[/bold]. Later runs only process what changed.\n"
            "If you already built one in another folder, set DEVOPSLLM_HOME to that folder "
            "instead.",
            highlight=False,
        )
        if (
            not assume_yes
            and sys.stdin.isatty()
            and not typer.confirm("Start the build?", default=True)
        ):
            raise typer.Exit(1)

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
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Don't ask before a first build")
    ] = False,
) -> None:
    """Build or refresh the local knowledge base at the revisions pinned in knowledge.lock
    (the latest revision for sources not yet locked). With no options, ingests all sources."""
    _run_ingest(source, all_sources, False, no_embed, embedding_model, as_json, yes)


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


@app.command()
def search(
    query: Annotated[str, typer.Argument(help="What to look for")],
    k: Annotated[int, typer.Option("--k", "-k", min=1, max=50, help="Results to show")] = 5,
    software: Annotated[list[str] | None, typer.Option("--software", help="e.g. docker")] = None,
    source: Annotated[list[str] | None, typer.Option("--source", "-s")] = None,
    version: Annotated[str | None, typer.Option("--version")] = None,
    rerank: Annotated[
        bool, typer.Option("--rerank", help="Rerank with the cross-encoder (slow; see ADR-005)")
    ] = False,
    explain: Annotated[bool, typer.Option("--explain", help="Show per-list ranks/timings")] = False,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Search the local knowledge base (no LLM involved)."""
    from devopsllm.retrieval.factory import KnowledgeBaseMissing, build_retriever
    from devopsllm.retrieval.retriever import Filters
    from devopsllm.security.sanitize import for_terminal

    try:
        retriever = build_retriever(_settings(), rerank=rerank)
    except KnowledgeBaseMissing as e:
        console.print(str(e))
        raise typer.Exit(1) from e
    if retriever.embedder is None:
        console.print(
            "[yellow]vector index unavailable — keyword search only "
            "(run `devopsllm ingest`)[/yellow]"
        )
    res = retriever.search(
        query,
        k=k,
        filters=Filters(tuple(software or ()), tuple(source or ()), version),
        rerank=rerank,
    )
    if as_json:
        out.print_json(
            json.dumps(
                {
                    "query": query,
                    "query_class": res.query.query_class,
                    "software_detected": res.query.software,
                    "reranked": res.reranked,
                    "timings_ms": {k_: round(v, 1) for k_, v in res.timings_ms.items()},
                    "hits": [
                        {
                            "rank": i,
                            "chunk_id": h.chunk_id,
                            "title": h.title,
                            "url": h.url,
                            "source": h.source_id,
                            "software": h.software,
                            "version": h.version,
                            "heading_path": h.heading_path,
                            "score": round(h.score, 4),
                            "ranks": h.ranks,
                            "commands": h.commands,
                            "has_warning": h.has_warning,
                            "text": h.text,
                        }
                        for i, h in enumerate(res.hits, 1)
                    ],
                }
            )
        )
        return
    if not res.hits:
        out.print("no results")
        raise typer.Exit(3)
    for i, h in enumerate(res.hits, 1):
        snippet = " ".join(h.text.split())[:300]
        out.print(f"[bold]{i}. {for_terminal(h.heading_path)}[/bold]", highlight=False)
        out.print(
            f"   [dim]{for_terminal(h.url or h.doc_id)}  ·  {h.source_id}"
            f"{'' if h.version in ('latest', 'local') else ' ' + h.version}[/dim]",
            highlight=False,
        )
        out.print("   " + for_terminal(snippet), highlight=False, markup=False)
        if h.commands:
            out.print(
                "   [green]$[/green] " + for_terminal("  ·  ".join(h.commands[:3])), highlight=False
            )
        if h.has_warning:
            out.print("   [yellow]⚠ this section contains a documented warning[/yellow]")
        if explain:
            out.print(f"   [dim]ranks {h.ranks}  score {h.score:.3f}[/dim]", highlight=False)
        out.print()
    if explain:
        q = res.query
        out.print(
            f"[dim]class={q.query_class} software={q.software} terms={q.terms} "
            f"identifiers={q.identifiers} reranked={res.reranked}\n"
            f"timings ms: { {k_: round(v) for k_, v in res.timings_ms.items()} }[/dim]",
            highlight=False,
        )


@app.command()
def models(as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """List the pinned local LLMs and whether they are downloaded."""
    from devopsllm.llm.catalog import DEFAULT_LLM, LLM_MODELS
    from devopsllm.llm.models import local_path

    settings = _settings()
    rows = [
        {
            "id": m.id,
            "default": m.id == DEFAULT_LLM,
            "params": m.params,
            "size_gb": round(m.size_bytes / 1e9, 2),
            "profile": m.profile,
            "license": m.license_spdx,
            "repo": m.repo,
            "downloaded": local_path(m, settings.models_dir).exists(),
            "notes": m.notes,
        }
        for m in LLM_MODELS.values()
    ]
    if as_json:
        out.print_json(json.dumps(rows))
        return
    t = Table(title="Local models (official publishers, sha256-pinned)")
    for col in ("id", "params", "size", "profile", "licence", "downloaded"):
        t.add_column(col)
    for r in rows:
        t.add_row(
            f"{r['id']}{' (default)' if r['default'] else ''}",
            str(r["params"]),
            f"{r['size_gb']} GB",
            str(r["profile"]),
            str(r["license"]),
            "yes" if r["downloaded"] else "no",
        )
    out.print(t)


@app.command("model-pull")
def model_pull(
    model: Annotated[str, typer.Argument(help="Model id from `devopsllm models`")],
) -> None:
    """Download a local model once (verified against its pinned sha256)."""
    from devopsllm.llm.catalog import LLM_MODELS
    from devopsllm.llm.models import ModelUnavailable, ensure_model

    if model not in LLM_MODELS:
        console.print(f"[red]unknown model {model!r}[/red]; known: {', '.join(LLM_MODELS)}")
        raise typer.Exit(EXIT_USAGE)
    try:
        path = ensure_model(LLM_MODELS[model], _settings().models_dir)
    except ModelUnavailable as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from e
    out.print(f"verified: {path}")


_RISK_STYLE = {0: "green", 1: "yellow", 2: "red", 3: "bold red"}


def _render_answer(ans: Answer) -> None:
    from devopsllm.security.sanitize import for_terminal

    out.rule("[bold]DevOps LLM[/bold]")
    out.print(for_terminal(ans.text), markup=False, highlight=False)
    if ans.commands:
        out.print()
    for c in ans.commands:
        r = c.risk
        style = _RISK_STYLE[r.level]
        tag = "documented" if c.provenance == "documentation" else "model inference — verify"
        out.print(f"  [{style}]$ {for_terminal(c.command)}[/{style}]", highlight=False)
        meta = (
            f"    [dim]{for_terminal(c.purpose)} · {c.source or 'no source'} · {tag} · "
            f"risk: {r.label}{' · ' + ', '.join(sorted(r.flags)) if r.flags else ''}[/dim]"
        )
        out.print(meta, highlight=False)
        if r.level >= 2 or r.flags - {"privileged"}:
            out.print(
                f"    [{style}]⚠ {'; '.join(dict.fromkeys(r.reasons))}[/{style}]", highlight=False
            )
            if r.safer:
                out.print(f"    [cyan]safer: {for_terminal(r.safer)}[/cyan]", highlight=False)
    for w in ans.warnings:
        out.print(f"[yellow]⚠ {for_terminal(w)}[/yellow]", highlight=False)
    out.print("\n[bold]Sources[/bold]")
    for i, h in enumerate(ans.sources, 1):
        sid = f"S{i}"
        mark = "•" if sid in ans.cited else " "
        out.print(
            f" {mark} [{sid}] {for_terminal(h.heading_path)}  [dim]{h.url}[/dim]", highlight=False
        )
    conf_style = {"high": "green", "medium": "yellow", "low": "red", "insufficient": "red"}
    out.print(
        f"\nConfidence: [{conf_style[ans.confidence]}]{ans.confidence}"
        f"[/{conf_style[ans.confidence]}]  ·  model: {ans.model}  ·  "
        + (
            "[green]processed locally — nothing left this machine[/green]"
            if ans.local_model
            else "[red]question was sent to a remote endpoint[/red]"
        )
        + f"  ·  {ans.timings_ms.get('total', 0) / 1000:.1f}s"
    )


@app.command()
def ask(
    question: Annotated[str, typer.Argument(help="Your DevOps question")],
    model: Annotated[str | None, typer.Option("--model", "-m", help="Local model id")] = None,
    endpoint: Annotated[
        str | None,
        typer.Option(
            help="Use an already running OpenAI-compatible server (must be on this machine "
            "unless DEVOPSLLM_ALLOW_REMOTE_LLM=1)"
        ),
    ] = None,
    software: Annotated[list[str] | None, typer.Option("--software")] = None,
    context: Annotated[
        str | None, typer.Option(help="Your environment, e.g. 'Ubuntu 24.04'")
    ] = None,
    threads: Annotated[int | None, typer.Option()] = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Answer a question from the local knowledge base with a local model (never executes
    anything; no network access beyond this machine)."""
    import os

    from devopsllm.answer.service import AnswerService
    from devopsllm.core.netguard import NetworkBlocked, local_only
    from devopsllm.llm.catalog import DEFAULT_LLM, LLM_MODELS
    from devopsllm.llm.models import ModelUnavailable, ensure_model
    from devopsllm.llm.provider import LLMError, OpenAICompatibleProvider, remote_allowed
    from devopsllm.llm.server import LlamaServer, ServerError, find_llama_server
    from devopsllm.retrieval.factory import KnowledgeBaseMissing, build_retriever
    from devopsllm.retrieval.retriever import Filters

    settings = _settings()
    model_id = model or DEFAULT_LLM
    if model_id not in LLM_MODELS and not endpoint:
        console.print(f"[red]unknown model {model_id!r}[/red]; see `devopsllm models`")
        raise typer.Exit(EXIT_USAGE)
    os.environ["HF_HUB_OFFLINE"] = "1"  # everything needed must already be on disk
    server = None
    guard = local_only() if not remote_allowed() else None
    try:
        if guard:
            guard.__enter__()
        retriever = build_retriever(settings, threads=threads)
        if endpoint:
            provider = OpenAICompatibleProvider(endpoint, model=model_id, dialect="generic")
        else:
            spec = LLM_MODELS[model_id]
            path = ensure_model(spec, settings.models_dir, download=False)
            binary = find_llama_server(settings.home)
            if binary is None:
                console.print(
                    "[red]llama-server not found.[/red] Install llama.cpp or set "
                    "DEVOPSLLM_LLAMA_SERVER (see docs/models.md)."
                )
                raise typer.Exit(4)
            console.print(f"[dim]starting local model {model_id} …[/dim]")
            server = LlamaServer(
                binary, path, spec, threads=threads, log_path=settings.home / "llama-server.log"
            )
            server.start()
            provider = OpenAICompatibleProvider(server.base_url, model=model_id)
        service = AnswerService(retriever, provider, model_id)
        with console.status("thinking (locally) …"):
            ans = service.ask(question, Filters(software=tuple(software or ())), context)
    except (KnowledgeBaseMissing, ModelUnavailable, ServerError, LLMError, NetworkBlocked) as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(4) from e
    finally:
        if server:
            server.stop()
        if guard:
            guard.__exit__(None, None, None)
    if as_json:
        out.print_json(json.dumps(ans.to_dict()))
    else:
        _render_answer(ans)
    if ans.abstained:
        raise typer.Exit(3)


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Bind address (keep 127.0.0.1)")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port")] = 8484,
    model: Annotated[str | None, typer.Option("--model", "-m")] = None,
    threads: Annotated[int | None, typer.Option()] = None,
) -> None:
    """Run the local API (OpenAI-compatible, for Open WebUI) with the model kept loaded.

    Set DEVOPSLLM_API_TOKEN to require `Authorization: Bearer <token>` (mandatory when
    binding to anything other than loopback)."""
    import os

    from devopsllm.answer.service import AnswerService
    from devopsllm.api.server import ApiState, create_server
    from devopsllm.core.netguard import is_loopback_host, local_only
    from devopsllm.llm.catalog import DEFAULT_LLM, LLM_MODELS
    from devopsllm.llm.models import ModelUnavailable, ensure_model
    from devopsllm.llm.provider import OpenAICompatibleProvider
    from devopsllm.llm.server import LlamaServer, ServerError, find_llama_server
    from devopsllm.retrieval.factory import KnowledgeBaseMissing, build_retriever
    from devopsllm.store.db import KnowledgeStore

    settings = _settings()
    token = os.environ.get("DEVOPSLLM_API_TOKEN") or None
    if not is_loopback_host(host) and not token:
        console.print(
            f"[red]Refusing to listen on {host} without DEVOPSLLM_API_TOKEN.[/red] "
            "Binding beyond 127.0.0.1 exposes the API to your network."
        )
        raise typer.Exit(EXIT_USAGE)
    model_id = model or DEFAULT_LLM
    if model_id not in LLM_MODELS:
        console.print(f"[red]unknown model {model_id!r}[/red]; see `devopsllm models`")
        raise typer.Exit(EXIT_USAGE)
    os.environ["HF_HUB_OFFLINE"] = "1"
    spec = LLM_MODELS[model_id]
    binary = find_llama_server(settings.home)
    if binary is None:
        console.print("[red]llama-server not found[/red] (see docs/models.md)")
        raise typer.Exit(4)
    with local_only():  # the whole server process can only talk to this machine
        try:
            retriever = build_retriever(settings, threads=threads)
            path = ensure_model(spec, settings.models_dir, download=False)
        except (KnowledgeBaseMissing, ModelUnavailable) as e:
            console.print(f"[red]{e}[/red]")
            raise typer.Exit(4) from e
        store = KnowledgeStore(settings.db_path)
        stats = store.stats()
        store.close()
        console.print(f"loading {model_id} …")
        llama = LlamaServer(
            binary, path, spec, threads=threads, log_path=settings.home / "llama-server.log"
        )
        try:
            llama.start()
        except ServerError as e:
            console.print(f"[red]{e}[/red]")
            raise typer.Exit(4) from e
        try:
            service = AnswerService(retriever, OpenAICompatibleProvider(llama.base_url), model_id)
            state = ApiState(service, retriever, model_id, token, stats)
            httpd = create_server(state, host, port)
            console.print(
                f"DevOps LLM API on [bold]http://{host}:{port}[/bold] "
                f"(OpenAI-compatible base URL: http://{host}:{port}/v1)"
                + (" · token required" if token else "")
                + "\nPress Ctrl+C to stop.",
                highlight=False,
            )
            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                console.print("stopping …")
            finally:
                httpd.server_close()
        finally:
            llama.stop()


@app.command("eval-answers")
def eval_answers(
    model: Annotated[list[str] | None, typer.Option("--model", "-m")] = None,
    dataset: Annotated[str, typer.Option()] = "evaluation/dataset/answers-v0.jsonl",
    out_file: Annotated[str | None, typer.Option("--out")] = None,
    threads: Annotated[int | None, typer.Option()] = None,
) -> None:
    """Benchmark local models on DevOpsBench answers (runs fully offline)."""
    import os
    from pathlib import Path

    from devopsllm.answer.service import AnswerService
    from devopsllm.core.netguard import local_only
    from devopsllm.eval.answers import answers_report, load_answer_dataset, run_answers
    from devopsllm.llm.catalog import LLM_MODELS
    from devopsllm.llm.models import ensure_model
    from devopsllm.llm.provider import OpenAICompatibleProvider
    from devopsllm.llm.server import LlamaServer, find_llama_server
    from devopsllm.retrieval.factory import build_retriever

    settings = _settings()
    model_ids = model or list(LLM_MODELS)
    items = load_answer_dataset(Path(dataset))
    binary = find_llama_server(settings.home)
    if binary is None:
        console.print("[red]llama-server not found[/red]")
        raise typer.Exit(4)
    os.environ["HF_HUB_OFFLINE"] = "1"
    results = []
    with local_only():
        retriever = build_retriever(settings, threads=threads)
        for mid in model_ids:
            spec = LLM_MODELS[mid]
            console.print(f"[bold]{mid}[/bold]")
            with LlamaServer(
                binary,
                ensure_model(spec, settings.models_dir, download=False),
                spec,
                threads=threads,
                log_path=settings.home / "llama-server.log",
            ) as srv:
                service = AnswerService(retriever, OpenAICompatibleProvider(srv.base_url), mid)
                results.append(
                    run_answers(
                        service, items, mid, log=lambda m: console.print(m, highlight=False)
                    )
                )
    md = answers_report(results, len(items))
    out.print(md, markup=False, highlight=False)
    if out_file:
        Path(out_file).parent.mkdir(parents=True, exist_ok=True)
        Path(out_file).write_text(md, encoding="utf-8")


@app.command("eval-retrieval")
def eval_retrieval(
    dataset: Annotated[str, typer.Option(help="JSONL questions with gold doc-id globs")] = (
        "evaluation/dataset/retrieval-v0.jsonl"
    ),
    config: Annotated[list[str] | None, typer.Option("--config", "-c")] = None,
    out_file: Annotated[str | None, typer.Option("--out", help="Write a Markdown report")] = None,
    threads: Annotated[int | None, typer.Option(help="ONNX threads")] = None,
) -> None:
    """Run the DevOpsBench retrieval split and report hit@k / MRR / latency per config."""
    from pathlib import Path

    from devopsllm.eval.retrieval import CONFIGS, load_dataset, report_markdown, run
    from devopsllm.retrieval.factory import build_retriever

    configs = config or list(CONFIGS)
    unknown = [c for c in configs if c not in CONFIGS]
    if unknown:
        console.print(f"[red]unknown config(s) {unknown}; known: {list(CONFIGS)}[/red]")
        raise typer.Exit(EXIT_USAGE)
    questions = load_dataset(Path(dataset))
    needs_rerank = any(CONFIGS[c][1] for c in configs)
    retriever = build_retriever(_settings(), rerank=needs_rerank, threads=threads)
    if retriever.embedder is None and any(c != "bm25" for c in configs):
        console.print("[red]vector index unavailable — run `devopsllm ingest` first[/red]")
        raise typer.Exit(1)
    results = run(retriever, questions, configs)
    md = report_markdown(results, questions, f"Retrieval evaluation ({Path(dataset).name})")
    out.print(md, markup=False, highlight=False)
    if out_file:
        Path(out_file).parent.mkdir(parents=True, exist_ok=True)
        Path(out_file).write_text(md, encoding="utf-8")


def main() -> None:
    try:
        app()
    except KeyboardInterrupt:
        console.print("interrupted")
        sys.exit(130)


if __name__ == "__main__":
    main()
