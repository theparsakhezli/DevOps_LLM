"""Privacy guarantees (no data leaves the machine) and answer validation."""

from __future__ import annotations

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import pytest

from devopsllm.answer.service import AnswerService, grounded
from devopsllm.core.netguard import NetworkBlocked, is_loopback_host, local_only
from devopsllm.llm.provider import OpenAICompatibleProvider, RemoteEndpointRefused
from tests.unit.test_retrieval import _retriever, kb  # noqa: F401 - pytest fixture

# --------------------------------------------------------------------------- network guard


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost", "127.5.0.1", "[::1]"])
def test_loopback_hosts(host: str) -> None:
    assert is_loopback_host(host)


@pytest.mark.parametrize("host", ["8.8.8.8", "10.0.0.5", "example.com", "0.0.0.0", "::"])
def test_non_loopback_hosts(host: str) -> None:
    assert not is_loopback_host(host)


def test_guard_blocks_outbound_and_dns() -> None:
    with local_only():
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        with pytest.raises(NetworkBlocked):
            s.connect(("1.1.1.1", 443))
        s.close()
        with pytest.raises(NetworkBlocked):
            socket.getaddrinfo("huggingface.co", 443)
        with pytest.raises(NetworkBlocked):
            socket.create_connection(("example.com", 80), timeout=1)
    # restored afterwards (getaddrinfo of a literal IP needs no network)
    assert socket.getaddrinfo("127.0.0.1", 80)


def test_guard_allows_loopback() -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    with local_only():
        c = socket.create_connection(("127.0.0.1", port), timeout=2)
        c.close()
    srv.close()


# --------------------------------------------------------------------------- provider


def test_remote_endpoints_refused_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEVOPSLLM_ALLOW_REMOTE_LLM", raising=False)
    with pytest.raises(RemoteEndpointRefused):
        OpenAICompatibleProvider("https://api.example.com")
    with pytest.raises(RemoteEndpointRefused):
        OpenAICompatibleProvider("http://192.168.1.20:8080")
    assert OpenAICompatibleProvider("http://127.0.0.1:8080").is_local
    monkeypatch.setenv("DEVOPSLLM_ALLOW_REMOTE_LLM", "1")
    assert not OpenAICompatibleProvider("https://api.example.com").is_local


class _FakeLLM(BaseHTTPRequestHandler):
    reply: ClassVar[dict[str, Any]] = {}
    seen: ClassVar[list[dict[str, Any]]] = []

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _FakeLLM.seen.append(body)
        payload = {
            "model": "fake",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "choices": [{"message": {"content": json.dumps(_FakeLLM.reply)}}],
        }
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def fake_llm():  # type: ignore[no-untyped-def]
    server = HTTPServer(("127.0.0.1", 0), _FakeLLM)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _FakeLLM.seen = []
    yield server
    server.shutdown()


def test_answer_pipeline_validates_model_output(kb, fake_llm) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    _FakeLLM.reply = {
        "enough_evidence": True,
        "answer": "Use lsof [S1]. Also see [S9].",
        "commands": [
            {"command": "lsof -i :8080", "purpose": "find the process", "source": "S1"},
            {"command": "lsof --magic-flag 8080", "purpose": "invented", "source": "S1"},
            {"command": "sudo rm -rf /", "purpose": "never", "source": "S7"},
        ],
        "warnings": [],
        "sources_used": ["S1", "S9"],
    }
    port = fake_llm.server_address[1]
    provider = OpenAICompatibleProvider(f"http://127.0.0.1:{port}")
    service = AnswerService(_retriever(kb), provider, "fake")
    with local_only():  # the whole answer path must work with all non-local network blocked
        ans = service.ask("which process uses network port 8080")
    body = _FakeLLM.seen[0]
    assert body["response_format"]["type"] == "json_schema"
    assert "SOURCES" in body["messages"][1]["content"]
    assert ans.cited == ["S1"]  # invented S9 dropped
    assert "[S9]" not in ans.text
    by_cmd = {c.command: c for c in ans.commands}
    assert by_cmd["lsof -i :8080"].provenance == "documentation"
    assert by_cmd["lsof --magic-flag 8080"].provenance == "inference"
    assert by_cmd["sudo rm -rf /"].risk.level == 3
    assert by_cmd["sudo rm -rf /"].source is None  # S7 does not exist
    assert ans.confidence in ("medium", "low")  # not every command is grounded
    assert ans.local_model and not ans.to_dict()["data_left_machine"]


def test_abstains_when_model_says_insufficient(kb, fake_llm) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    _FakeLLM.reply = {
        "enough_evidence": False,
        "answer": "The sources do not cover this.",
        "commands": [],
        "warnings": [],
        "sources_used": [],
    }
    provider = OpenAICompatibleProvider(f"http://127.0.0.1:{fake_llm.server_address[1]}")
    ans = AnswerService(_retriever(kb), provider, "fake").ask("port 8080 process")
    assert ans.abstained and ans.confidence == "insufficient"


@pytest.mark.parametrize(
    ("cmd", "text", "ok"),
    [
        ("lsof -i :8080", "lsof -i :<port>", True),
        ("sudo ss -lntp", "use `ss -lntp` to list", True),
        ("ss --made-up", "ss -lntp", False),
        ("docker logs --tail 100 web", "docker logs --tail 100 <container>", True),
        ("docker exec -it web sh", "docker logs <container>", False),  # wrong subcommand
        ("kubectl get pods", "nothing about it", False),
    ],
)
def test_grounding(cmd: str, text: str, ok: bool) -> None:
    assert grounded(cmd, text) is ok


@pytest.mark.parametrize(
    ("text", "prose"),
    [
        ('Find the line "PermitRootLogin" and change it to "PermitRootLogin no"', True),
        ("Edit the file /etc/ssh/sshd_config and restart sshd", True),
        ("PermitRootLogin no", False),
        ("sudo systemctl restart sshd", False),
        ("kubectl rollout undo deployment/web --to-revision=2", False),
    ],
)
def test_prose_is_not_a_command(text: str, prose: bool) -> None:
    from devopsllm.answer.service import looks_like_prose

    assert looks_like_prose(text) is prose


def test_truncated_model_json_is_repaired() -> None:
    from devopsllm.answer.service import parse_model_json

    cut = (
        '{"enough_evidence": true, "answer": "Prune unused objects [S1].", "commands": ['
        '{"command": "docker image prune", "purpose": "remove images", "source": "S1"}, '
        '{"command": "docker volume pr'
    )
    data = parse_model_json(cut)
    assert data["_truncated"] and data["answer"].startswith("Prune")
    assert data["commands"][0]["command"] == "docker image prune"
    assert parse_model_json("not json at all")["enough_evidence"] is False
    assert "_truncated" not in parse_model_json('{"answer": "x"}')
