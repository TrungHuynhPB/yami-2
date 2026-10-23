"""Size-capped public HTTP fetches with SSRF checks on every redirect."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from urllib.parse import urljoin

import httpx

from app.core.config import Settings
from app.core.errors import RetrievalFailure, SsrfError
from app.core.ssrf import Resolver, check_public_url, default_resolver
from app.core.status import RetrievalStatus

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)


def classify_status(status_code: int) -> RetrievalFailure:
    if status_code in {401, 403, 429}:
        return RetrievalFailure(RetrievalStatus.BLOCKED, f"HTTP {status_code}")
    if status_code in {404, 410}:
        return RetrievalFailure(RetrievalStatus.NOT_FOUND, f"HTTP {status_code}")
    if status_code >= 500:
        return RetrievalFailure(RetrievalStatus.FAILED, f"HTTP {status_code}")
    return RetrievalFailure(RetrievalStatus.FAILED, f"HTTP {status_code}")


@dataclass
class FetchBody:
    url: str
    status_code: int
    content_type: str
    body: bytes


class HttpFetcher:
    def __init__(
        self,
        client: httpx.AsyncClient,
        settings: Settings,
        *,
        resolver: Resolver = default_resolver,
    ) -> None:
        self.client = client
        self.settings = settings
        self.resolver = resolver
        self._hosts: dict[str, asyncio.Semaphore] = {}

    def _limiter(self, url: str) -> asyncio.Semaphore:
        from urllib.parse import urlsplit

        host = (urlsplit(url).hostname or "").lower()
        limiter = self._hosts.get(host)
        if limiter is None:
            limit = self.settings.adclarity_concurrency if "adclarity" in host else self.settings.per_host_concurrency
            limiter = asyncio.Semaphore(limit)
            self._hosts[host] = limiter
        return limiter

    async def _guard(self, url: str) -> None:
        try:
            await asyncio.to_thread(check_public_url, url, resolver=self.resolver)
        except SsrfError as exc:
            raise RetrievalFailure(RetrievalStatus.FAILED, exc.message) from exc

    async def get(self, url: str) -> FetchBody:
        current = url
        for _ in range(5):
            await self._guard(current)
            try:
                async with self._limiter(current):
                    async with self.client.stream(
                        "GET",
                        current,
                        follow_redirects=False,
                        headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
                    ) as response:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            location = response.headers.get("location")
                            if not location:
                                raise RetrievalFailure(RetrievalStatus.FAILED, "Redirect missing location")
                            current = urljoin(str(response.url), location)
                            continue
                        if response.status_code >= 400:
                            raise classify_status(response.status_code)
                        chunks: list[bytes] = []
                        total = 0
                        async for chunk in response.aiter_bytes():
                            total += len(chunk)
                            if total > self.settings.max_download_bytes:
                                raise RetrievalFailure(RetrievalStatus.FAILED, "File exceeds the download size limit")
                            chunks.append(chunk)
                        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                        return FetchBody(
                            url=str(response.url),
                            status_code=response.status_code,
                            content_type=content_type,
                            body=b"".join(chunks),
                        )
            except httpx.TimeoutException as exc:
                raise RetrievalFailure(RetrievalStatus.TIMEOUT, "Request timed out") from exc
            except httpx.TransportError as exc:
                raise RetrievalFailure(RetrievalStatus.FAILED, "Could not fetch URL") from exc
        raise RetrievalFailure(RetrievalStatus.FAILED, "Too many redirects")

    async def get_json(self, url: str) -> tuple[int, object]:
        fetched = await self.get(url)
        import json

        try:
            return fetched.status_code, json.loads(fetched.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RetrievalFailure(RetrievalStatus.FAILED, "Response was not JSON") from exc
