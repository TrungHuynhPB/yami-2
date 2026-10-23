import re
from urllib.parse import parse_qs, urlsplit

from app.core.status import RetrievalStatus
from app.retrieval.http import HttpFetcher
from app.retrieval.result import ResolveResult

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def youtube_video_id(url: str) -> str | None:
    parsed = urlsplit(url.strip())
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path_parts = [part for part in parsed.path.split("/") if part]
    if host == "youtu.be":
        candidate = path_parts[0] if path_parts else ""
        return candidate if _ID.match(candidate) else None
    if not (host.endswith("youtube.com") or host.endswith("youtube-nocookie.com")):
        return None
    if path_parts and path_parts[0] == "watch":
        video_id = parse_qs(parsed.query).get("v", [""])[0]
        return video_id if _ID.match(video_id) else None
    if len(path_parts) >= 2 and path_parts[0] in {"shorts", "embed", "live", "v"}:
        candidate = path_parts[1]
        return candidate if _ID.match(candidate) else None
    video_id = parse_qs(parsed.query).get("v", [""])[0]
    return video_id if _ID.match(video_id) else None


def youtube_thumbnail_urls(video_id: str) -> list[str]:
    base = f"https://i.ytimg.com/vi/{video_id}"
    return [f"{base}/maxresdefault.jpg", f"{base}/hqdefault.jpg", f"{base}/mqdefault.jpg"]


class YouTubeResolver:
    name = "youtube"

    def matches(self, platform: str) -> bool:
        return platform == "youtube"

    async def resolve(self, url: str, _fetcher: HttpFetcher) -> ResolveResult:
        video_id = youtube_video_id(url)
        if not video_id:
            return ResolveResult.failure(RetrievalStatus.UNSUPPORTED, "Could not read a YouTube video id")
        return ResolveResult.images(youtube_thumbnail_urls(video_id))
