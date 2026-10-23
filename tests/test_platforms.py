from app.retrieval.adclarity import adclarity_image_url
from app.retrieval.platform import detect_platform
from app.retrieval.youtube import youtube_thumbnail_urls, youtube_video_id


def test_platform_detection() -> None:
    assert detect_platform("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "youtube"
    assert detect_platform("https://youtu.be/dQw4w9WgXcQ") == "youtube"
    assert detect_platform("https://www.tiktok.com/@user/video/1") == "tiktok"
    assert detect_platform("https://www.instagram.com/p/abc/") == "instagram"
    assert detect_platform("https://www.facebook.com/reel/1") == "facebook"
    assert detect_platform("https://pin.it/abc") == "pinterest"
    assert detect_platform("https://x.com/user/status/1") == "x"
    assert detect_platform("https://twitter.com/user/status/1") == "x"
    assert detect_platform("https://cdn.example/ad_video.mp4") == "adclarity"
    assert detect_platform("https://media.adclarity.com/a.jpeg") == "adclarity"
    assert detect_platform("https://cdn.example/a.jpg", {"cdn.example"}) == "adclarity"
    assert detect_platform("https://cdn.example/a.jpg") == "generic"


def test_adclarity_rewrite() -> None:
    assert (
        adclarity_image_url("https://cdn.example/creative_video.mp4?x=1")
        == "https://cdn.example/creative.jpeg?x=1"
    )
    assert adclarity_image_url("https://cdn.example/creative.mp4") == "https://cdn.example/creative.jpeg"
    assert adclarity_image_url("https://cdn.example/creative.jpeg") == "https://cdn.example/creative.jpeg"


def test_youtube_ids() -> None:
    video_id = "dQw4w9WgXcQ"
    assert youtube_video_id(f"https://www.youtube.com/watch?v={video_id}") == video_id
    assert youtube_video_id(f"https://youtu.be/{video_id}?si=abc") == video_id
    assert youtube_video_id(f"https://www.youtube.com/shorts/{video_id}") == video_id
    assert youtube_video_id(f"https://www.youtube.com/embed/{video_id}") == video_id
    assert youtube_video_id("https://www.youtube.com/watch?v=short") is None
    assert youtube_thumbnail_urls(video_id)[0].endswith("/maxresdefault.jpg")
    assert youtube_thumbnail_urls(video_id)[1].endswith("/hqdefault.jpg")
