from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ResolveResult:
    status: str
    error: str | None = None
    image_urls: list[str] = field(default_factory=list)
    image_bytes: bytes | None = None
    video_url: str | None = None
    media_type: str = "unknown"

    @classmethod
    def failure(cls, status: str, error: str) -> ResolveResult:
        return cls(status=status, error=error)

    @classmethod
    def images(cls, urls: list[str], *, media_type: str = "image") -> ResolveResult:
        return cls(status="OK", image_urls=urls, media_type=media_type)

    @classmethod
    def video(cls, url: str) -> ResolveResult:
        return cls(status="OK", video_url=url, media_type="video")
