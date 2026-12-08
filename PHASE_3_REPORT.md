# DevOps LLM — Phase 3 Report (progress): Local LLM Answers

Date: 2026-12-08 · Status: **core working and benchmarked; not yet complete** (§6).

## 1. What the project owner asked for

- A model light enough for anyone's laptop or PC.
- Confidence that its answers are good.
- **No data leaks** while doing DevOps work.

## 2. What exists now

`devopsllm ask "<question>"` takes four steps:

1. **Retrieve** the relevant official documentation (hybrid search, Phase 2).
2. **Answer** with **Granite 4.1 3B** (IBM, Apache-2.0, 2.1 GB, CPU only) running in a local `llama-server` bound to 127.0.0.1. Output is constrained to a JSON schema that caps its length.
3. **Validate outside the model:**
   - citations to sources that weren't retrieved are dropped;
   - each command is checked against the cited documentation and marked *documented* or *model inference*;
   - each command is risk-classified by a deterministic rule pack (read-only → modifies → destructive → irreversible, plus flags such as privileged, network-exposure and remote-code), with banners and safer alternatives;
   - confidence is computed from those signals rather than the model's self-report;
   - instructions the model wrote into the command list are moved back into the text;
   - truncated output is repaired.
4. **Render** with the terminal sanitiser and the footer "processed locally — nothing left this machine".

## 3. No data leaks: enforced, with tests

| Guarantee | Mechanism | Test |
|---|---|---|
| The answer path cannot reach the network | Process-wide guard: non-loopback `connect` and DNS raise `NetworkBlocked` | `test_guard_blocks_outbound_and_dns`; the full answer pipeline runs under the guard |
| No accidental cloud model | Client refuses non-local endpoints unless `DEVOPSLLM_ALLOW_REMOTE_LLM=1`; answers carry `data_left_machine` | `test_remote_endpoints_refused_by_default` |
| The model server isn't reachable from the LAN | `llama-server --host 127.0.0.1 --no-webui` | in code (`llm/server.py`) |
| No hidden downloads at question time | `HF_HUB_OFFLINE=1`; the guard would block anyway | every `ask` and `eval-answers` run in this phase completed under the guard |
| No prompt logging | We log no queries; `llama-server.log` was checked and contains timings only | manual check, documented |
| No tampered binaries or models | Official publishers only; revision + SHA-256 pinned (model files and the llama.cpp b13056 release zip) | `ensure_model` verification |

Full statement and limits: [docs/privacy.md](docs/privacy.md).

## 4. Is the model good enough? DevOpsBench answers-v0

20 questions with required-command patterns and unsafe-advice patterns ([dataset](evaluation/dataset/answers-v0.jsonl), [report](evaluation/reports/answers-v0.md)). The whole run executed offline under the network guard.

| model | correct command | unsafe advice | commands verified in docs | "not enough evidence" |
|---|---|---|---|---|
| **granite-4.1-3b** (default) | **85%** | **0%** | **87%** | 10% |
| qwen3.5-0.8b | 75% | 0% | 54% | 75% (unreliable) |

The three Granite misses:

| Question | What it answered | Root cause |
|---|---|---|
| port 8080 | `ss -lt` without `-p` | lists the listener, but not the process |
| `.tar.gz` extraction | suggested `pax` | retrieval ranked the `pax` page above `tar` |
| auto-restart unless stopped | `--restart on-failure` | wrong restart policy |

Caveats: 20 questions is a small sample (one question = 5 points), and the questions were written by us. The benchmark needs to grow toward the 500 items planned in the MVP.

## 5. Speed and memory (measured, 12-core workstation)

| | |
|---|---|
| llama-server memory | 3.4–4.1 GB RSS (model file dominates; 4k vs 8k context made no measurable difference) |
| Model load | ~5–10 s |
| Prompt reading (~1.6k tokens) | 45–70 tokens/s |
| Answer writing | 3–7 tokens/s (the machine was memory-starved during benchmarks: 2 GB free, 5 GB swapped) |
| End to end | ~50 s idle, up to ~2.5 min under memory pressure |

The schema length caps cut a typical answer from 700 to ~300 generated tokens.

## 6. Not done yet (next steps)

1. **A warm server mode** (`devopsllm serve`, or reusing a running server) to remove the 5–10 s model load per question, then streaming output.
2. **The three misses:** retrieval for `tar`, flag completeness, and the restart policy. Add them to the retrieval benchmark.
3. **A larger answer benchmark**, plus Qwen3.5-4B (ggml-org, 3 GB) as the 8 GB+ option, measured on an idle machine.
4. **Risk-classifier hardening:** tree-sitter-bash parsing, SQL inside heredocs, and a labelled destructive-command recall set (target ≥ 98%).
5. **Remaining provider dialects** (Ollama native `num_ctx`, vLLM) and their contract tests.
6. **The HTTP API and OpenAI-compatible façade** (Phase 4), then Open WebUI (Phase 6).

Quality gates at this point: 218 tests pass (1 skipped on Windows); ruff, mypy `--strict` and bandit are clean.
