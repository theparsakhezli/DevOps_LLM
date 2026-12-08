# Using DevOps LLM in Open WebUI

Open WebUI gives you a browser chat interface. Every message still goes through the full DevOps LLM pipeline: local documentation search, the local model, citation and command checks, and risk labels. Nothing leaves your machine.

```text
browser ──▶ Open WebUI (Docker, 127.0.0.1:3000)
               │  OpenAI-compatible API
               ▼
            devopsllm serve (127.0.0.1:8484)
               ├─ hybrid search over the local knowledge base
               ├─ Granite 4.1 3B in llama-server (127.0.0.1, random port)
               └─ citation + grounding checks, risk classifier, sanitiser
```

## Start it

Requirements: Docker Desktop (or Docker Engine), and a knowledge base plus model from [knowledge-base.md](knowledge-base.md) and [models.md](models.md).

```powershell
# 1. one-time: create the Open WebUI secret
cd deploy\openwebui
copy .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"   # paste as WEBUI_SECRET_KEY in .env

# 2. start the DevOps LLM API (keep this window open)
devopsllm serve

# 3. in another window: start Open WebUI
cd deploy\openwebui
docker compose up -d
```

Open **http://127.0.0.1:3000** and choose the **devopsllm** model. To stop it, run `docker compose down` (your chats are kept) and press Ctrl+C in the `serve` window.

## What you'll see

Each answer contains:

- the answer text;
- each command in a code block with a risk badge (🟢 read-only, 🟡 modifies, 🔴 destructive, ⛔ irreversible) and a provenance tag (✅ documented / ❓ model inference — verify), plus a warning and a safer alternative for risky commands;
- the numbered sources, with cited ones marked and also shown as Open WebUI source cards;
- confidence, and "processed locally — nothing left this machine".

Answers take about 1–3 minutes on a CPU. Follow-up questions in the same chat keep the subject of the previous question.

## How it is locked down

| Setting | Why |
|---|---|
| Published on `127.0.0.1:3000` only | not reachable from your network |
| Only connection: the DevOps LLM API | no raw models that would bypass the safety checks (`ENABLE_OLLAMA_API=false`, direct connections off) |
| `OFFLINE_MODE`, telemetry and analytics off, no update checks, no community sharing | nothing phones home |
| Plugins, tools, functions, code execution, web search, image generation off | no code runs in the UI and no extra data paths |
| Open WebUI's own document search bypassed | DevOps LLM does retrieval; doing it twice would bloat prompts |
| Title, tag, follow-up and autocomplete generation off | each would occupy the small local model for a minute |
| CORS limited to `127.0.0.1:3000` / `localhost:3000` | the default is `*` |
| Image pinned by version **and** digest (`v0.13.5-slim@sha256:f5c3…`) | reproducible and tamper-evident |
| No login (`WEBUI_AUTH=false`) | single user on a localhost-only port. Set `WEBUI_AUTH=true` in `.env` on shared machines. |

All setting names were checked against the source code inside this exact image.

The DevOps LLM API itself:

- listens on 127.0.0.1 only, and refuses any other address unless `DEVOPSLLM_API_TOKEN` is set;
- runs under the network guard, so it cannot make outbound connections;
- doesn't log requests;
- strips remote images and uncited links from model output, so a crafted answer can't make your browser leak data.

**Privacy note:** unlike the CLI, Open WebUI **stores your chat history**, in the `open-webui-data` Docker volume on this machine. Delete chats in the UI, or remove everything with `docker compose down -v`.

## Measured on the development machine

| | |
|---|---|
| Open WebUI memory | ~330 MB (limit 1 GB) |
| End-to-end answer through Open WebUI | 113 s on a machine with 1.6 GB free RAM; expect less on an idle 8 GB+ machine |

## Other OpenAI-compatible clients

`devopsllm serve` speaks the OpenAI chat API, so any client works with base URL `http://127.0.0.1:8484/v1` and model `devopsllm`. Clients include LibreChat, Continue and scripts. A plain JSON API is available too: `POST /api/v1/ask` and `POST /api/v1/search`.
