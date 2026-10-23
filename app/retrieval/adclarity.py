from urllib.parse import urlsplit, urlunsplit

from app.retrieval.http import HttpFetcher
from app.retrieval.result import ResolveResult


def adclarity_image_url(url: str) -> str:
    parts = urlsplit(url.strip())
    path = parts.path
    lowered = path.lower()
    if "_video.mp4" in lowered:
        # Replace the matched suffix in the original path, preserving the rest of the casing around it.
        index = lowered.rfind("_video.mp4")
        path = path[:index] + ".jpeg"
    elif lowered.endswith(".mp4"):
        path = path[:-4] + ".jpeg"
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


class AdClarityResolver:
    name = "adclarity"

    def matches(self, platform: str) -> bool:
        return platform == "adclarity"

    async def resolve(self, url: str, _fetcher: HttpFetcher) -> ResolveResult:
        return ResolveResult.images([adclarity_image_url(url)])
