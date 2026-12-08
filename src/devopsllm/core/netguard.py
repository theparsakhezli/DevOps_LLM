"""Process-wide network guard: the "no data leaks" guarantee for question answering.

While active, every socket connection and DNS lookup made by *this Python process* (our
code and every library it loads) is refused unless it targets the local machine
(loopback). Answering a question therefore cannot send the question, retrieved context
or anything else off the machine — even through a misbehaving dependency.

Scope, stated plainly: this guards our process. The model runtime (llama-server) is a
separate process; it is started bound to 127.0.0.1, is given a local model file, and has no
telemetry (ADR-004). Remote LLM endpoints are refused unless the user opts in explicitly.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

_LOCAL_NAMES = {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"}


class NetworkBlocked(RuntimeError):
    """Raised when code tries to reach a non-local address while the guard is active."""


def is_loopback_host(host: str) -> bool:
    h = host.strip("[]").lower()
    if h in _LOCAL_NAMES:
        return True
    try:
        return ipaddress.ip_address(h.split("%", 1)[0]).is_loopback
    except ValueError:
        return False


_active = 0
_orig_connect = socket.socket.connect
_orig_connect_ex = socket.socket.connect_ex
_orig_getaddrinfo = socket.getaddrinfo


def _check_address(sock: socket.socket, address: Any) -> None:
    if sock.family in (socket.AF_INET, socket.AF_INET6):
        host = str(address[0])
        if not is_loopback_host(host):
            raise NetworkBlocked(
                f"blocked outbound connection to {host}:{address[1]} — DevOps LLM only talks "
                "to the local machine while answering (set up a remote endpoint explicitly "
                "if you really want one)"
            )


def _guarded_connect(self: socket.socket, address: Any) -> None:
    _check_address(self, address)
    _orig_connect(self, address)


def _guarded_connect_ex(self: socket.socket, address: Any) -> int:
    _check_address(self, address)
    return _orig_connect_ex(self, address)


def _guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
    if host is not None and not is_loopback_host(str(host)):
        raise NetworkBlocked(f"blocked DNS lookup of {host!r} while answering locally")
    return _orig_getaddrinfo(host, *args, **kwargs)


def _install() -> None:
    socket.socket.connect = _guarded_connect  # type: ignore[method-assign,assignment]
    socket.socket.connect_ex = _guarded_connect_ex  # type: ignore[method-assign,assignment]
    socket.getaddrinfo = _guarded_getaddrinfo


def _uninstall() -> None:
    socket.socket.connect = _orig_connect  # type: ignore[method-assign]
    socket.socket.connect_ex = _orig_connect_ex  # type: ignore[method-assign]
    socket.getaddrinfo = _orig_getaddrinfo


@contextmanager
def local_only() -> Iterator[None]:
    """Block all non-loopback network access for the duration (re-entrant)."""
    global _active
    if _active == 0:
        _install()
    _active += 1
    try:
        yield
    finally:
        _active -= 1
        if _active == 0:
            _uninstall()
