from urllib.parse import quote

from app.core.errors import RetrievalFailure
from app.core.status import RetrievalStatus
from app.retrieval.http import HttpFetcher
from app.retrieval.result import ResolveResult


async def resolve_oembed(fetcher: HttpFetcher, endpoint: str, page_url: str) -> ResolveResult:
    target = f"{endpoint}{'&' if '?' in endpoint else '?'}url={quote(page_url, safe='')}"
    try:
        _status, payload = await fetcher.get_json(target)
    except RetrievalFailure as exc:
        return ResolveResult.failure(exc.status, exc.message)
    if not isinstance(payload, dict):
        return ResolveResult.failure(RetrievalStatus.FAILED, "oEmbed payload was not an object")
    thumbnail = payload.get("thumbnail_url")
    if isinstance(thumbnail, str) and thumbnail.startswith(("http://", "https://")):
        return ResolveResult.images([thumbnail])
    return ResolveResult.failure(RetrievalStatus.FAILED, "oEmbed response did not include a thumbnail")
