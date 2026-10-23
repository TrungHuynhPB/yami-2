"""Platform detection shared by parsing and resolvers."""

from urllib.parse import urlsplit

_IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".tif", ".tiff")
_VIDEO_EXTENSIONS = (".mp4", ".webm", ".mov", ".m4v")


def hostname(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        return host[4:]
    return host


def detect_platform(url: str, extra_adclarity_hosts: set[str] | None = None) -> str:
    host = hostname(url)
    path = urlsplit(url).path.lower()
    extras = extra_adclarity_hosts or set()
    if host in extras or "adclarity" in host or "_video.mp4" in path:
        return "adclarity"
    if host == "youtu.be" or host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        return "youtube"
    if "tiktok.com" in host:
        return "tiktok"
    if host.endswith("instagram.com") or host.endswith("instagr.am"):
        return "instagram"
    if host.endswith("facebook.com") or host.endswith("fb.com") or host.endswith("fb.watch"):
        return "facebook"
    if "pinterest." in host or host == "pin.it":
        return "pinterest"
    if host in {"x.com", "twitter.com"} or host.endswith(".x.com") or host.endswith(".twitter.com"):
        return "x"
    return "generic"


def is_direct_image(url: str) -> bool:
    path = urlsplit(url).path.lower()
    return path.endswith(_IMAGE_EXTENSIONS)


def is_direct_video(url: str) -> bool:
    path = urlsplit(url).path.lower()
    return path.endswith(_VIDEO_EXTENSIONS)
