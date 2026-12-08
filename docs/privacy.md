# Privacy: what stays on your machine

DevOps LLM is built so that **asking a question never sends anything off your machine**: not the question, not the context you paste (configs, logs, hostnames), not the retrieved documentation and not the answer.

## What runs where

| Component | Where | Network |
|---|---|---|
| Your question, pasted context, answers | this process, in memory | none |
| Knowledge base (SQLite + vectors) | `DEVOPSLLM_HOME` on disk | none |
| Embedding model (ONNX) | this process | none at question time (`HF_HUB_OFFLINE=1` is forced) |
| LLM (`llama-server` + a local GGUF file) | a child process listening on **127.0.0.1 only**, web UI disabled | loopback only |

## When the network *is* used (and only then)

| Command | Contacts | Sends |
|---|---|---|
| `devopsllm ingest` / `update` | github.com (the doc repositories in `knowledge/sources/`) | ordinary git fetches, nothing about you |
| `devopsllm model-pull`, first `ingest` | huggingface.co (pinned model files) | file downloads; HF telemetry is disabled |

`ask`, `search`, `eval-answers` and `eval-retrieval` never use the network.

## How this is enforced, not just promised

1. **Network guard.** While `ask` runs, every socket connection and DNS lookup by the DevOps LLM process is refused unless it targets the local machine (`src/devopsllm/core/netguard.py`). This covers our code and every library we load. A dependency that tried to "phone home" would get an error instead.
2. **Loopback-only LLM client.** The model client refuses any non-local endpoint (`RemoteEndpointRefused`). Using a remote or cloud model requires setting `DEVOPSLLM_ALLOW_REMOTE_LLM=1` explicitly. Answers then say *"question was sent to a remote endpoint"*, and `--json` output carries `"data_left_machine": true`.
3. **Local server binding.** `llama-server` is started with `--host 127.0.0.1` and `--no-webui`, so it is not reachable from your network.
4. **No telemetry anywhere.** None in our code. Hugging Face telemetry is disabled, llama.cpp has none, and Open WebUI's telemetry is disabled in the planned Compose file.
5. **No query logs.** We don't log questions. `llama-server.log` records timings only; we checked that it contains no prompt text.
6. **Verified downloads.** Model and runtime files come from official publishers and are pinned by revision and SHA-256, so a tampered file is rejected.

## Verify it yourself

```bash
pytest tests/unit/test_privacy_and_answers.py   # guard blocks outbound connections and DNS; remote endpoints refused;
                                                # the full answer pipeline runs with all non-local network blocked
devopsllm ask "…" --json | grep data_left_machine   # → false
```

You can also run `devopsllm ask` with your network disconnected. It works the same.

## Open WebUI

The optional browser UI runs in Docker on `127.0.0.1:3000` with telemetry, update checks, plugins, web search and its own model connections switched off ([open-webui.md](open-webui.md)). It talks only to the local DevOps LLM API. Unlike the CLI, it **stores chat history** in a Docker volume on this machine.

## Limits, stated plainly

- The network guard protects the DevOps LLM Python process. `llama-server` is a separate program: it is given only a local model file, listens only on loopback, and has no telemetry, but our guard does not wrap it.
- If you opt into a remote endpoint, your question and the retrieved documentation are sent to it. That is the point of the opt-in, and it is labelled on every answer.
- Anything you paste into a question is held in memory only and never written to disk by us, but your terminal's scroll-back and shell history are outside our control.
