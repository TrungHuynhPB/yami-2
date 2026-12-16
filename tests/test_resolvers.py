import socket

import httpx
import respx

from app.core.config import Settings
from app.retrieval.http import HttpFetcher
from app.retrieval.social import GenericResolver, OpenGraphResolver, TikTokResolver
from app.retrieval.youtube import YouTubeResolver


def _public_resolver(host: str, port: int):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", port))]


def _settings() -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://yami:yami@localhost:5432/yami",
        redis_url="redis://localhost:6379/0",
        max_download_bytes=100_000,
        per_host_concurrency=2,
        http_timeout_seconds=5,
    )


async def test_youtube_resolver_does_not_fetch() -> None:
    result = await YouTubeResolver().resolve("https://youtu.be/dQw4w9WgXcQ", None)  # type: ignore[arg-type]
    assert result.status == "OK"
    assert any(url.endswith("/hqdefault.jpg") for url in result.image_urls)


async def test_tiktok_oembed_without_thumbnail_is_still_a_video() -> None:
    with respx.mock:
        respx.get(url__startswith="https://www.tiktok.com/oembed").mock(
            return_value=httpx.Response(
                200,
                json={
                    "type": "video",
                    "html": "<iframe src=\"https://www.tiktok.com/player/v1/1\"></iframe>",
                    "embed_product_id": "1",
                },
            )
        )
        async with httpx.AsyncClient() as client:
            fetcher = HttpFetcher(client, _settings(), resolver=_public_resolver)
            result = await TikTokResolver().resolve("https://www.tiktok.com/@a/video/1", fetcher)
    assert result.status == "OK"
    assert result.media_type == "video"
    assert result.image_urls == []


async def test_tiktok_oembed_thumbnail() -> None:
    with respx.mock:
        respx.get(url__startswith="https://www.tiktok.com/oembed").mock(
            return_value=httpx.Response(200, json={"thumbnail_url": "https://cdn.example/thumb.jpg"})
        )
        async with httpx.AsyncClient() as client:
            fetcher = HttpFetcher(client, _settings(), resolver=_public_resolver)
            result = await TikTokResolver().resolve("https://www.tiktok.com/@a/video/1", fetcher)
    assert result.status == "OK"
    assert result.image_urls == ["https://cdn.example/thumb.jpg"]


async def test_tiktok_block_is_recorded() -> None:
    with respx.mock:
        respx.get(url__startswith="https://www.tiktok.com/oembed").mock(return_value=httpx.Response(403))
        async with httpx.AsyncClient() as client:
            fetcher = HttpFetcher(client, _settings(), resolver=_public_resolver)
            result = await TikTokResolver().resolve("https://www.tiktok.com/@a/video/1", fetcher)
    assert result.status == "BLOCKED"


async def test_facebook_og_image_and_login_wall() -> None:
    resolver = OpenGraphResolver("facebook")
    page = "https://www.facebook.com/example/posts/1"
    with respx.mock:
        respx.get(page).mock(
            return_value=httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text='<html><meta property="og:image" content="https://cdn.example/fb.jpg"></html>',
            )
        )
        async with httpx.AsyncClient() as client:
            fetcher = HttpFetcher(client, _settings(), resolver=_public_resolver)
            found = await resolver.resolve(page, fetcher)
    assert found.image_urls == ["https://cdn.example/fb.jpg"]

    with respx.mock:
        respx.get(page).mock(
            return_value=httpx.Response(
                200,
                headers={"content-type": "text/html"},
                text="<html><title>Log in to Facebook</title></html>",
            )
        )
        async with httpx.AsyncClient() as client:
            fetcher = HttpFetcher(client, _settings(), resolver=_public_resolver)
            blocked = await resolver.resolve(page, fetcher)
    assert blocked.status == "BLOCKED"


async def test_direct_image_and_unsupported_page() -> None:
    resolver = GenericResolver()
    direct = await resolver.resolve("https://cdn.example/photo.jpg", None)  # type: ignore[arg-type]
    assert direct.image_urls == ["https://cdn.example/photo.jpg"]
    page = "https://example.com/article"
    with respx.mock:
        respx.get(page).mock(
            return_value=httpx.Response(200, headers={"content-type": "text/html"}, text="<html><p>No media</p></html>")
        )
        async with httpx.AsyncClient() as client:
            fetcher = HttpFetcher(client, _settings(), resolver=_public_resolver)
            missing = await resolver.resolve(page, fetcher)
    assert missing.status == "UNSUPPORTED"
