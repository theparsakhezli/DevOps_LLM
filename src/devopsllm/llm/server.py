"""Manage a local llama.cpp `llama-server` process (bound to 127.0.0.1 only)."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from contextlib import closing
from pathlib import Path

from devopsllm.llm.catalog import GGUFModelSpec


class ServerError(RuntimeError):
    pass


def find_llama_server(home: Path) -> Path | None:
    """DEVOPSLLM_LLAMA_SERVER, then <home>/runtime/llama-*/, then PATH."""
    exe = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    if env := os.environ.get("DEVOPSLLM_LLAMA_SERVER"):
        p = Path(env)
        return p if p.is_file() else None
    runtime = home / "runtime"
    if runtime.is_dir():
        found = sorted(runtime.glob(f"llama-*/{exe}"), reverse=True)
        if found:
            return found[0]
    w = shutil.which(exe)
    return Path(w) if w else None


def _free_port() -> int:
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class LlamaServer:
    """Start llama-server for one model; use as a context manager."""

    def __init__(
        self,
        binary: Path,
        model_path: Path,
        spec: GGUFModelSpec,
        threads: int | None = None,
        log_path: Path | None = None,
    ) -> None:
        self.binary = binary
        self.model_path = model_path
        self.spec = spec
        self.threads = threads or max(1, (os.cpu_count() or 2) - 1)
        self.log_path = log_path
        self.port = 0
        self.proc: subprocess.Popen[bytes] | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self, timeout: float = 180.0) -> None:
        self.port = _free_port()
        args = [
            str(self.binary),
            "--model",
            str(self.model_path),
            "--host",
            "127.0.0.1",  # never listen on the network
            "--port",
            str(self.port),
            "--ctx-size",
            str(self.spec.context),
            "--threads",
            str(self.threads),
            "--parallel",
            "1",
            "--no-webui",
            "--jinja",
        ]
        log = self.log_path.open("ab") if self.log_path else subprocess.DEVNULL
        self.proc = subprocess.Popen(args, stdout=log, stderr=log)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise ServerError(
                    f"llama-server exited with code {self.proc.returncode}"
                    + (f"; see {self.log_path}" if self.log_path else "")
                )
            try:
                with urllib.request.urlopen(f"{self.base_url}/health", timeout=2) as r:  # noqa: S310  # nosec B310
                    if r.status == 200:
                        return
            except OSError:
                pass
            time.sleep(0.5)
        self.stop()
        raise ServerError(f"llama-server did not become ready within {timeout:.0f}s")

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def __enter__(self) -> LlamaServer:
        self.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()
