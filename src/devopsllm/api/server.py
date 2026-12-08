"""Local HTTP API (ADR-006): an OpenAI-compatible façade for Open WebUI and other chat
clients, plus DevOps LLM's own JSON endpoints.

Built on the standard library only (no web framework): a single-user local service does not
need one, and every dependency we skip is one less supply-chain risk.

Endpoints
  GET  /v1/models                 OpenAI-compatible model list ("devopsllm")
  POST /v1/chat/completions       OpenAI-compatible chat (stream or not); full pipeline
  GET  /api/v1/health             liveness + model + knowledge stats
  POST /api/v1/ask                {"query", "context"?, "software"?} → Answer JSON
  POST /api/v1/search             {"query", "k"?, "software"?} → hits (no LLM)
"""

from __future__ import annotations

import hmac
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from devopsllm import __version__
from devopsllm.answer.render import render_markdown
from devopsllm.answer.service import Answer, AnswerService
from devopsllm.retrieval.retriever import Filters, Retriever

MODEL_ID = "devopsllm"
MAX_BODY = 256 * 1024
MAX_QUESTION = 4000


class ApiState:
    def __init__(
        self,
        service: AnswerService,
        retriever: Retriever,
        model_name: str,
        token: str | None,
        stats: dict[str, Any],
    ) -> None:
        self.service = service
        self.retriever = retriever
        self.model_name = model_name
        self.token = token
        self.stats = stats
        self.lock = threading.Lock()  # one CPU generation at a time


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # [{"type": "text", "text": "..."}, …]
        return "\n".join(
            str(p.get("text", ""))
            for p in content
            if isinstance(p, dict) and p.get("type") == "text"
        )
    return ""


def question_from_messages(messages: list[dict[str, Any]]) -> tuple[str, str | None]:
    """Last user message is the question; the previous user message (if any) is passed as
    context so follow-ups like "and on Kubernetes?" keep their subject."""
    users = [
        _text_of(m.get("content"))
        for m in messages
        if isinstance(m, dict) and m.get("role") == "user"
    ]
    users = [u.strip() for u in users if u.strip()]
    if not users:
        return "", None
    context = f"Earlier question in this chat: {users[-2][:500]}" if len(users) > 1 else None
    return users[-1][:MAX_QUESTION], context


def is_ui_task(question: str) -> bool:
    """Open WebUI background tasks (title/tags/follow-ups) are prompts starting with
    '### Task:'. They must not occupy the local model for a minute."""
    return question.lstrip().startswith("### Task:")


def _chunk(cid: str, created: int, delta: dict[str, Any], finish: str | None = None) -> bytes:
    payload = {
        "id": cid,
        "object": "chat.completion.chunk",
        "created": created,
        "model": MODEL_ID,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()


def annotations_for(ans: Answer) -> list[dict[str, Any]]:
    out = []
    for i, h in enumerate(ans.sources, 1):
        if h.url and f"S{i}" in ans.cited:
            out.append(
                {
                    "type": "url_citation",
                    "url_citation": {"url": h.url, "title": f"[S{i}] {h.heading_path}"},
                }
            )
    return out


def make_handler(state: ApiState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = f"devopsllm/{__version__}"
        sys_version = ""

        def log_message(self, format: str, *args: Any) -> None:
            pass  # never log request lines: they can contain questions

        # ---------------------------------------------------------------- helpers
        def _json(self, code: int, obj: Any) -> None:
            data = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _error(self, code: int, msg: str) -> None:
            self._json(code, {"error": {"message": msg, "type": "invalid_request_error"}})

        def _authorized(self) -> bool:
            if not state.token:
                return True
            auth = self.headers.get("Authorization", "")
            ok = auth.startswith("Bearer ") and hmac.compare_digest(auth[7:], state.token)
            if not ok:
                self._error(401, "missing or invalid bearer token")
            return ok

        def _body(self) -> dict[str, Any] | None:
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                n = -1
            if n < 0 or n > MAX_BODY:
                self._error(413, "request body too large")
                return None
            try:
                obj = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                self._error(400, "body is not valid JSON")
                return None
            if not isinstance(obj, dict):
                self._error(400, "body must be a JSON object")
                return None
            return obj

        # ---------------------------------------------------------------- routes
        def do_GET(self) -> None:
            if not self._authorized():
                return
            if self.path.rstrip("/") == "/v1/models":
                self._json(
                    200,
                    {
                        "object": "list",
                        "data": [
                            {
                                "id": MODEL_ID,
                                "object": "model",
                                "created": 0,
                                "owned_by": "local",
                                "name": f"DevOps LLM ({state.model_name}, local)",
                            }
                        ],
                    },
                )
            elif self.path.rstrip("/") in ("/api/v1/health", "/health"):
                self._json(
                    200,
                    {
                        "status": "ok",
                        "model": state.model_name,
                        "version": __version__,
                        "knowledge": state.stats,
                        "local_model": state.service.llm.is_local,
                    },
                )
            else:
                self._error(404, "not found")

        def do_POST(self) -> None:
            if not self._authorized():
                return
            path = self.path.rstrip("/")
            body = self._body()
            if body is None:
                return
            if path == "/v1/chat/completions":
                self._chat(body)
            elif path == "/api/v1/ask":
                q = str(body.get("query", "")).strip()[:MAX_QUESTION]
                if not q:
                    return self._error(400, "query is required")
                with state.lock:
                    ans = state.service.ask(
                        q, Filters(software=tuple(body.get("software") or ())), body.get("context")
                    )
                self._json(200, ans.to_dict())
            elif path == "/api/v1/search":
                q = str(body.get("query", "")).strip()[:MAX_QUESTION]
                if not q:
                    return self._error(400, "query is required")
                k = max(1, min(int(body.get("k", 5)), 50))
                res = state.retriever.search(
                    q, k=k, filters=Filters(software=tuple(body.get("software") or ()))
                )
                self._json(
                    200,
                    {
                        "query": q,
                        "hits": [
                            {
                                "title": h.heading_path,
                                "url": h.url,
                                "source": h.source_id,
                                "version": h.version,
                                "chunk_id": h.chunk_id,
                                "text": h.text,
                                "commands": h.commands,
                                "ranks": h.ranks,
                            }
                            for h in res.hits
                        ],
                    },
                )
            else:
                self._error(404, "not found")

        def _chat(self, body: dict[str, Any]) -> None:
            messages = body.get("messages")
            if not isinstance(messages, list):
                return self._error(400, "messages must be a list")
            question, context = question_from_messages(messages)
            stream = bool(body.get("stream"))
            cid, created = f"chatcmpl-{uuid.uuid4().hex[:24]}", int(time.time())
            if not question:
                return self._error(400, "no user message")
            if is_ui_task(question):
                return self._complete(cid, created, "DevOps question", [], stream)

            result: dict[str, Any] = {}

            def work() -> None:
                try:
                    with state.lock:
                        result["answer"] = state.service.ask(question, None, context)
                except Exception as e:  # report, don't crash the server
                    result["error"] = f"{type(e).__name__}: {e}"

            worker = threading.Thread(target=work, daemon=True)
            worker.start()
            if stream:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(_chunk(cid, created, {"role": "assistant", "content": ""}))
                self.wfile.flush()
                while worker.is_alive():  # keep the connection alive during CPU generation
                    worker.join(timeout=5)
                    if worker.is_alive():
                        self.wfile.write(b": generating locally\n\n")
                        self.wfile.flush()
            else:
                worker.join()
            if "error" in result:
                text, notes = f"⚠️ DevOps LLM could not answer: {result['error']}", []
            else:
                ans: Answer = result["answer"]
                text, notes = render_markdown(ans), annotations_for(ans)
            self._complete(cid, created, text, notes, stream, headers_sent=stream)

        def _complete(
            self,
            cid: str,
            created: int,
            text: str,
            notes: list[dict[str, Any]],
            stream: bool,
            headers_sent: bool = False,
        ) -> None:
            if not stream:
                msg: dict[str, Any] = {"role": "assistant", "content": text}
                if notes:
                    msg["annotations"] = notes
                return self._json(
                    200,
                    {
                        "id": cid,
                        "object": "chat.completion",
                        "created": created,
                        "model": MODEL_ID,
                        "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                    },
                )
            if not headers_sent:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(_chunk(cid, created, {"role": "assistant", "content": ""}))
            for i in range(0, len(text), 400):
                self.wfile.write(_chunk(cid, created, {"content": text[i : i + 400]}))
            if notes:
                self.wfile.write(_chunk(cid, created, {"annotations": notes}))
            self.wfile.write(_chunk(cid, created, {}, "stop"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

    return Handler


def create_server(state: ApiState, host: str, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(state))
    server.daemon_threads = True
    return server
