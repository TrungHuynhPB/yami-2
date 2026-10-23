"""Reject fetches that are not public http(s) URLs.

DNS rebinding between this check and the socket connect is a known limitation.
The worker resolves and checks immediately before each request, including redirects.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Sequence
from typing import Any
from urllib.parse import urlsplit

from app.core.errors import SsrfError

Resolver = Callable[[str, int], Sequence[Any]]

_BLOCKED_HOSTS = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata.internal",
}


def default_resolver(host: str, port: int) -> Sequence[Any]:
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)


def _ip_is_blocked(raw: str) -> bool:
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return True
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv4Address) and ip in ipaddress.ip_network("100.64.0.0/10"))
        or (isinstance(ip, ipaddress.IPv4Address) and ip in ipaddress.ip_network("198.18.0.0/15"))
    )


def check_public_url(url: str, *, resolver: Resolver = default_resolver) -> None:
    parsed = urlsplit(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise SsrfError("Only http and https URLs can be fetched")
    if parsed.username or parsed.password:
        raise SsrfError("URLs with credentials are rejected")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host in _BLOCKED_HOSTS or host.endswith(".localhost") or host.endswith(".local"):
        raise SsrfError("Host is not a public address")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        ipaddress.ip_address(host)
        literal = True
    except ValueError:
        literal = False
    if literal:
        if _ip_is_blocked(host):
            raise SsrfError("Host is not a public address")
        return
    try:
        records = resolver(host, port)
    except socket.gaierror as exc:
        raise SsrfError("Could not resolve host") from exc
    if not records:
        raise SsrfError("Could not resolve host")
    for record in records:
        sockaddr = record[4]
        ip = sockaddr[0]
        # IPv6 mapped form from getaddrinfo can include a zone; strip it.
        ip = ip.split("%", 1)[0]
        if _ip_is_blocked(ip):
            raise SsrfError("Host resolves to a non-public address")
