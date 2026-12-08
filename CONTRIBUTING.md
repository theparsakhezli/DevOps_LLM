# Contributing to DevOps LLM

Thanks for helping. Start by reading the [Phase 0 report](PHASE_0_REPORT.md) and the [ADRs](docs/adr/README.md). They explain why the project looks the way it does.

## Ground rules

1. **Never commit third-party documentation.** Add a *recipe* in `knowledge/sources/*.toml` instead (ADR-009). Test fixtures must be original content you wrote.
2. **Every new source needs a verified licence.** Include the SPDX id, the attribution string and the `redistributable` flag, and link the licence file in your PR description. Non-commercial, no-derivatives or "all rights reserved" sources are not accepted.
3. **No command execution.** The MVP is advisory only (ADR-008).
4. **Tests before "done".** Parsers need fixture tests, and chunking changes must keep the code-block-integrity property test green.
5. **Change `PARSER_VERSION`** (`src/devopsllm/ingestion/parsers/__init__.py`) whenever parser or chunker output changes, so existing knowledge bases re-process. The embedding cache prevents unnecessary re-embedding.

## Development

```bash
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
make install
make check          # ruff + mypy --strict + offline tests
```

A small real ingest (needs network the first time, then works offline):

```bash
export DEVOPSLLM_HOME=$PWD/.devopsllm-home
devopsllm ingest -s openssh-man -s tldr-pages
```

## Developer Certificate of Origin

Contributions are accepted under Apache-2.0 with a DCO sign-off. Commit with `git commit -s`, which adds a `Signed-off-by:` line certifying the [DCO](https://developercertificate.org/).
