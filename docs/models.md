# Local models

DevOps LLM answers with a small model that runs on your own CPU. No GPU, account or API key is needed, and nothing leaves your machine ([privacy.md](privacy.md)).

## Setup

```bash
devopsllm models                       # what's available and downloaded
devopsllm model-pull granite-4.1-3b    # once: 2.1 GB, verified against a pinned SHA-256
```

You also need llama.cpp's `llama-server`, from the official [llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases). DevOps LLM finds it in one of three places:

1. `DEVOPSLLM_LLAMA_SERVER` (a full path to the binary);
2. `$DEVOPSLLM_HOME/runtime/llama-*/llama-server`;
3. your `PATH`.

## Models

| id | params | file | RAM (measured) | answers-v0 correct / unsafe | use when |
|---|---|---|---|---|---|
| **granite-4.1-3b** (default) | 3B | 2.1 GB | ~3.4–4.1 GB for llama-server | 85% / 0% | laptops and PCs with ≥ 8 GB RAM |
| qwen3.5-0.8b | 0.8B | 0.8 GB | ~1.5 GB *(estimate)* | 75% / 0% | 4 GB machines; less reliable |

Both are Apache-2.0 and come from official publishers (IBM and ggml-org). Scores are from DevOpsBench answers-v0 (20 questions; [report](../evaluation/reports/answers-v0.md)). Re-run the benchmark yourself with `devopsllm eval-answers`.

## Speed

On CPU, time is spent in three places:

| Stage | Measured on a 12-core workstation |
|---|---|
| Loading the model | ~5–10 s |
| Reading ~1.6k tokens of retrieved documentation | ~45–70 tokens/s |
| Writing the answer | 3–7 tokens/s, depending on load |

A typical answer takes **about 50 s on an idle machine**, and up to ~2.5 minutes when the machine is short on memory. `devopsllm search` returns the relevant documentation in under 0.2 s if you just want the sources.

## Why the model isn't fine-tuned

The model doesn't need to *know* DevOps. It reads the retrieved official documentation and must cite it. Every command is checked against that documentation (*documented* vs *model inference*) and labelled by a deterministic risk classifier, whatever the model claims. Quality is measured on DevOpsBench, and fine-tuning is only worth doing if those measurements show a gap that retrieval and prompting can't close.
