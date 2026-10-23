import os

from app.services.url_cache import cache_key, evict_oldest, lookup, store


def _save(cache, url: str, marker: bytes) -> None:
    store(
        cache,
        url,
        body=marker,
        thumbnail=b"RIFF" + marker,
        media_type="image",
        phash=11,
        dhash=22,
        ocr_text=None,
        high_water=1.1,
        usage=lambda _path: 0.0,
    )


def test_store_then_lookup_returns_hashes_and_webp(tmp_path) -> None:
    cache = tmp_path / "cache"
    _save(cache, "https://ads.adclarity.com/a.jpeg", b"jpeg-a")
    found = lookup(cache, "https://ads.adclarity.com/a.jpeg")
    assert found is not None
    assert found.phash == 11
    assert found.dhash == 22
    assert found.thumbnail == b"RIFFjpeg-a"
    assert (cache / cache_key("https://ads.adclarity.com/a.jpeg") / "body.bin").read_bytes() == b"jpeg-a"
    assert lookup(cache, "https://ads.adclarity.com/missing.jpeg") is None


def test_evicts_oldest_first_and_a_read_does_not_refresh_age(tmp_path) -> None:
    cache = tmp_path / "cache"
    urls = ["https://ads.adclarity.com/old.jpeg", "https://ads.adclarity.com/new.jpeg"]
    for index, url in enumerate(urls):
        _save(cache, url, f"body-{index}".encode())
        when = 1_000 + index
        os.utime(cache / cache_key(url), (when, when))

    assert lookup(cache, urls[0]) is not None

    def usage(_path) -> float:
        left = [child for child in cache.iterdir() if child.is_dir() and not child.name.startswith(".")]
        return 0.95 if len(left) > 1 else 0.50

    removed = evict_oldest(cache, high_water=0.90, usage=usage)
    assert removed == 1
    assert lookup(cache, urls[0]) is None
    kept = lookup(cache, urls[1])
    assert kept is not None
    assert kept.thumbnail == b"RIFFbody-1"
