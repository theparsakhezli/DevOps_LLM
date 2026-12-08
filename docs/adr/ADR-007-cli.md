# ADR-007: CLI as a first-class interface; Python with Typer + Rich

- Status: Accepted (Phase 0)
- Date: 2026-11-30

## Context

The primary user lives in a terminal, often over SSH on the very machine they are troubleshooting. The CLI is also the fastest feedback loop for development and evaluation. The project brief requires `ask`, `search`, `explain`, `troubleshoot`, `source`, `doctor`, `version`, `ingest`, `update` and, later, `--shell`.

## Decision

1. **Language: Python 3.11+** for the whole backend, CLI included. The retrieval and ML ecosystem (tokenisers, ONNX Runtime, sentence-transformers alternatives, evaluation tooling) is Python-native, and one language keeps contribution friction low. A single-binary distribution is a later investigation (PyInstaller/Nuitka, or a thin Go/Rust client talking to the API). It is not an MVP goal.
2. **Framework: Typer** for command parsing and **Rich** for rendering. Rich is already a Typer dependency.
3. **Two execution modes, one code path:**
   - *Embedded mode* (default for `pip install`): the CLI imports `devopsllm.core` directly, with no server needed.
   - *Client mode*: when `DEVOPSLLM_API_URL` is set, or a running API is detected, the CLI calls `/api/v1/*`. This is how the CLI talks to the Docker Compose stack.
4. The CLI contract is stable and scriptable: `--json` on every command emits the same schema as the API, and exit codes are documented (0 ok, 2 usage, 3 abstained / insufficient evidence, 4 backend unavailable).
5. **`devopsllm "question"`** with no subcommand is an alias for `ask`. Subcommands win on name collisions; `devopsllm ask "search"` asks the word "search".
6. The renderer, not the LLM, produces safety banners and the sources block ([security-model §3.3](../security/security-model.md)). All model text is sanitised of terminal control sequences before printing.
7. `explain` and `troubleshoot` are `ask` with a forced query class. `search` never calls the LLM. `source N` reads from a local "last answer" cache stored under the user data dir with 0600 permissions, which can be turned off.
8. `doctor` only runs a fixed list of read-only probes: OS release, kernel, CPU and RAM, and the version of docker/kubectl/systemd/etc. if present. It never takes model output as input.

## Alternatives considered

- **Go or Rust CLI**: better single-binary story, but it splits the codebase into two languages before we know the core works. Revisit after the MVP.
- **Click directly**: works, but Typer gives typed signatures and help text for free with almost no extra weight.
- **Textual TUI**: attractive for `--shell`, but deferred. The plain REPL comes first.

## Consequences

- Python startup time (~200–400 ms including imports) adds to latency. Mitigations: import heavy modules lazily, and in client mode the CLI stays light.
- Embedded mode loads the embedder and reranker per invocation, which is slow on cold start. We will measure this, and recommend `devopsllm serve` (a background API) for heavy use.
