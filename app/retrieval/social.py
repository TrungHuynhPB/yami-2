from urllib.parse import urlsplit

from app.core.errors import RetrievalFailure
from app.core.status import RetrievalStatus
from app.retrieval.html_meta import extract_image_url
from app.retrieval.http import HttpFetcher
from app.retrieval.oembed import resolve_oembed
from app.retrieval.result import ResolveResult

_LOGIN_MARKERS = ("/login", "/checkpoint", "/accounts/login", "/signin")


def _looks_like_login(url: str) -> bool:
    path = urlsplit(url).path.lower()
    return any(marker in path for marker in _LOGIN_MARKERS)


class TikTokResolver:
    name = "tiktok"

    def matches(self, platform: str) -> bool:
        return platform == "tiktok"

    async def resolve(self, url: str, fetcher: HttpFetcher) -> ResolveResult:
        return await resolve_oembed(fetcher, "https://www.tiktok.com/oembed", url, allow_embed_without_thumbnail=True)


class PinterestResolver:
    name = "pinterest"

    def matches(self, platform: str) -> bool:
        return platform == "pinterest"

    async def resolve(self, url: str, fetcher: HttpFetcher) -> ResolveResult:
        return await resolve_oembed(fetcher, "https://www.pinterest.com/oembed.json", url)


class XResolver:
    name = "x"

    def matches(self, platform: str) -> bool:
        return platform == "x"

    async def resolve(self, url: str, fetcher: HttpFetcher) -> ResolveResult:
        return await resolve_oembed(fetcher, "https://publish.twitter.com/oembed", url)


class OpenGraphResolver:
    """One public HTML fetch. A block or login wall is recorded and not bypassed."""

    def __init__(self, name: str) -> None:
        self.name = name

    def matches(self, platform: str) -> bool:
        return platform == self.name

    async def resolve(self, url: str, fetcher: HttpFetcher) -> ResolveResult:
        try:
            fetched = await fetcher.get(url)
        except RetrievalFailure as exc:
            return ResolveResult.failure(exc.status, exc.message)
        if _looks_like_login(fetched.url):
            return ResolveResult.failure(RetrievalStatus.BLOCKED, "Page redirected to a login wall")
        content_type = fetched.content_type
        if content_type.startswith("image/"):
            return ResolveResult(status="OK", image_bytes=fetched.body, media_type="image")
        if "html" not in content_type and not fetched.body.lstrip().lower().startswith((b"<!doctype html", b"<html")):
            return ResolveResult.failure(RetrievalStatus.FAILED, "Page was not HTML")
        try:
            html = fetched.body.decode("utf-8", errors="replace")
        except UnicodeDecodeError:
            return ResolveResult.failure(RetrievalStatus.FAILED, "Could not read HTML")
        image = extract_image_url(html, fetched.url)
        if not image:
            lowered = html.lower()
            if _looks_like_login(fetched.url) or any(token in lowered for token in ("log in", "login", "sign up")):
                return ResolveResult.failure(RetrievalStatus.BLOCKED, "Page did not expose a public preview")
            return ResolveResult.failure(RetrievalStatus.FAILED, "No public preview image found")
        return ResolveResult.images([image])


class GenericResolver:
    name = "generic"

    def matches(self, platform: str) -> bool:
        return platform == "generic"

    async def resolve(self, url: str, fetcher: HttpFetcher) -> ResolveResult:
        from app.retrieval.platform import is_direct_image, is_direct_video

        if is_direct_image(url):
            return ResolveResult.images([url])
        if is_direct_video(url):
            return ResolveResult.video(url)
        try:
            fetched = await fetcher.get(url)
        except RetrievalFailure as exc:
            return ResolveResult.failure(exc.status, exc.message)
        if fetched.content_type.startswith("image/"):
            return ResolveResult(status="OK", image_bytes=fetched.body, media_type="image")
        if fetched.content_type.startswith("video/"):
            return ResolveResult(status="OK", image_bytes=None, video_url=url, media_type="video")
        if "html" in fetched.content_type or fetched.body.lstrip().lower().startswith((b"<!doctype html", b"<html")):
            html = fetched.body.decode("utf-8", errors="replace")
            image = extract_image_url(html, fetched.url)
            if image:
                return ResolveResult.images([image])
            return ResolveResult.failure(RetrievalStatus.UNSUPPORTED, "No public media found for this URL")
        return ResolveResult.failure(RetrievalStatus.UNSUPPORTED, "URL did not look like a supported media page")
