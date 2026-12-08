"""LLM providers (ADR-004): one OpenAI-compatible client with small per-runtime dialects.

Uses only the standard library (no SDKs). Remote endpoints are refused unless explicitly
allowed: by default the only reachable model is one running on this machine.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

from devopsllm.core.netguard import is_loopback_host


class LLMError(RuntimeError):
    pass


class RemoteEndpointRefused(LLMError):
    pass


@dataclass
class ChatResult:
    content: str
    prompt_tokens: int
    completion_tokens: int
    model: str


class LLMProvider(Protocol):
    @property
    def is_local(self) -> bool: ...

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        json_schema: dict[str, Any] | None = None,
        max_tokens: int = 700,
        temperature: float = 0.1,
    ) -> ChatResult: ...


def remote_allowed() -> bool:
    return os.environ.get("DEVOPSLLM_ALLOW_REMOTE_LLM", "") == "1"


class OpenAICompatibleProvider:
    """POST /v1/chat/completions. `dialect` adjusts the few fields runtimes disagree on."""

    def __init__(
        self,
        base_url: str,
        model: str = "local",
        dialect: str = "llamacpp",
        api_key: str | None = None,
        timeout: float = 300.0,
        allow_remote: bool | None = None,
    ) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise LLMError(f"invalid LLM endpoint {base_url!r}")
        self.base_url = base_url.rstrip("/")
        self.local = is_loopback_host(parsed.hostname)
        if not self.local and not (remote_allowed() if allow_remote is None else allow_remote):
            raise RemoteEndpointRefused(
                f"{parsed.hostname} is not this machine. DevOps LLM keeps questions local by "
                "default; set DEVOPSLLM_ALLOW_REMOTE_LLM=1 to send them there knowingly."
            )
        self.model = model
        self.dialect = dialect
        self.api_key = api_key
        self.timeout = timeout

    @property
    def is_local(self) -> bool:
        return self.local

    def _body(
        self,
        messages: list[dict[str, str]],
        json_schema: dict[str, Any] | None,
        max_tokens: int,
        temperature: float,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False,
        }
        if json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "schema": json_schema, "strict": True},
            }
        if self.dialect in ("llamacpp", "vllm"):
            # thinking off: latency matters on CPU and the answer is grounded in sources
            body["chat_template_kwargs"] = {"enable_thinking": False}
        return body

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        json_schema: dict[str, Any] | None = None,
        max_tokens: int = 700,
        temperature: float = 0.1,
    ) -> ChatResult:
        data = json.dumps(self._body(messages, json_schema, max_tokens, temperature)).encode()
        req = urllib.request.Request(  # noqa: S310 - scheme validated in __init__
            f"{self.base_url}/v1/chat/completions",
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}),
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310  # nosec B310
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise LLMError(f"LLM endpoint returned {e.code}: {e.read()[:300]!r}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise LLMError(f"LLM endpoint unreachable: {e}") from e
        try:
            msg = payload["choices"][0]["message"]
            content = msg.get("content") or ""
            usage = payload.get("usage", {})
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(f"unexpected LLM response: {str(payload)[:300]}") from e
        if "<think>" in content:  # generic dialect: strip reasoning if a model emits it
            content = content.split("</think>", 1)[-1]
        return ChatResult(
            content.strip(),
            int(usage.get("prompt_tokens", 0)),
            int(usage.get("completion_tokens", 0)),
            str(payload.get("model", self.model)),
        )
