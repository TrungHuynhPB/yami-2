import socket

import pytest

from app.core.errors import SsrfError
from app.core.ssrf import check_public_url


def _resolver(ip: str):
    def resolve(host: str, port: int):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    return resolve


def test_rejects_non_http_and_literals() -> None:
    with pytest.raises(SsrfError):
        check_public_url("file:///etc/passwd")
    with pytest.raises(SsrfError):
        check_public_url("http://127.0.0.1/secret")
    with pytest.raises(SsrfError):
        check_public_url("http://169.254.169.254/latest/meta-data")
    with pytest.raises(SsrfError):
        check_public_url("http://10.1.1.1/internal")
    with pytest.raises(SsrfError):
        check_public_url("http://user:pass@example.com/a")


def test_blocks_localhost_names_without_dns() -> None:
    def explode(host: str, port: int):
        raise AssertionError(f"DNS should not be queried for {host}")

    with pytest.raises(SsrfError):
        check_public_url("http://localhost/admin", resolver=explode)
    with pytest.raises(SsrfError):
        check_public_url("http://metadata.google.internal/", resolver=explode)


def test_dns_policy() -> None:
    check_public_url("https://cdn.example/a.jpg", resolver=_resolver("8.8.8.8"))
    with pytest.raises(SsrfError):
        check_public_url("https://cdn.example/a.jpg", resolver=_resolver("192.168.1.20"))
    with pytest.raises(SsrfError):
        check_public_url("https://cdn.example/a.jpg", resolver=_resolver("127.0.0.1"))
