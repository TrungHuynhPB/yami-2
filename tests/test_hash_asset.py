import uuid
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

from PIL import Image

from app.services.processor import DiskBudget, Download, hash_asset


async def test_hash_asset_returns_phash_dhash_and_webp(tmp_path) -> None:
    image = Image.new("RGB", (80, 60), (220, 20, 20))
    for x in range(20):
        for y in range(20):
            image.putpixel((x, y), (10, 10, 240))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    download = Download(body=buffer.getvalue(), content_type="image/png")
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="yami-hash-test")
    try:
        outcome = await hash_asset(
            download,
            asset_id=uuid.uuid4(),
            session_id=uuid.uuid4(),
            data_dir=tmp_path,
            ocr_enabled=False,
            hash_max_px=512,
            thumbnail_max_px=320,
            disk=DiskBudget(0, 10_000_000),
            executor=executor,
        )
    finally:
        executor.shutdown(wait=True)

    assert outcome is not None
    assert outcome.status == "OK"
    assert outcome.phash is not None
    assert outcome.dhash is not None
    assert outcome.thumbnail_path is not None
    assert open(outcome.thumbnail_path, "rb").read().startswith(b"RIFF")
