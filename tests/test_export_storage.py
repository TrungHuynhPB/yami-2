import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from io import BytesIO

from openpyxl import load_workbook
from PIL import Image

from app.services.exporting import export_row, rows_to_json, rows_to_xlsx
from app.services.imaging import compute_hashes, load_rgb, write_thumbnail
from app.services.processor import DiskBudget
from app.services.storage import ensure_layout, orphan_directories, remove_session_dir, session_root


def test_export_roundtrip() -> None:
    row = export_row(
        row_index=1,
        source_url="https://cdn.example/a.jpg",
        platform="generic",
        media_type="image",
        retrieval_status="OK",
        retrieval_error=None,
        group_id="group-1",
        group_name="Group 1",
        irrelevant=False,
        assignment_source="auto",
        phash=255,
        dhash=1,
        ocr_text=None,
        source_columns={"campaign": "spring"},
    )
    payload = rows_to_json([row])
    assert b"https://cdn.example/a.jpg" in payload
    workbook = load_workbook(BytesIO(rows_to_xlsx([row])))
    sheet = workbook.active
    assert sheet is not None
    headers = [cell.value for cell in next(sheet.iter_rows(max_row=1))]
    assert "source_url" in headers
    assert "campaign" in headers
    values = {
        headers[index]: cell.value
        for index, cell in enumerate(next(sheet.iter_rows(min_row=2, max_row=2)))
    }
    assert values["source_url"] == "https://cdn.example/a.jpg"
    assert values["group_name"] == "Group 1"
    assert values["campaign"] == "spring"
    assert values["phash"] == "00000000000000ff"
    assert values["isFaulty"] == "FALSE"
    marked = export_row(
        row_index=2,
        source_url="https://cdn.example/b.jpg",
        platform="generic",
        media_type="image",
        retrieval_status="OK",
        retrieval_error=None,
        group_id=None,
        group_name=None,
        irrelevant=False,
        faulty=True,
        assignment_source="manual",
        phash=None,
        dhash=None,
        ocr_text=None,
        source_columns={"IS_FAULTY": "yes", "advertiser_name": "Omo"},
    )
    assert marked["isFaulty"] == "TRUE"
    assert "IS_FAULTY" not in marked
    assert marked["advertiser_name"] == "Omo"


def test_hash_and_thumbnail(tmp_path) -> None:
    image = Image.new("RGB", (80, 60), (220, 20, 20))
    for x in range(20):
        for y in range(20):
            image.putpixel((x, y), (10, 10, 240))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    raw = buffer.getvalue()
    loaded = load_rgb(raw, max_px=512)
    again = load_rgb(raw, max_px=512)
    assert compute_hashes(loaded) == compute_hashes(again)
    other = Image.new("RGB", (80, 60), (10, 180, 30))
    other_buffer = BytesIO()
    other.save(other_buffer, format="PNG")
    assert compute_hashes(loaded) != compute_hashes(load_rgb(other_buffer.getvalue(), max_px=512))
    destination = tmp_path / "thumb.webp"
    write_thumbnail(loaded, destination, max_px=32)
    assert destination.read_bytes().startswith(b"RIFF")


def test_session_directory_cleanup(tmp_path) -> None:
    session_id = uuid.uuid4()
    other_id = uuid.uuid4()
    root = session_root(tmp_path, session_id)
    ensure_layout(root)
    (root / "thumbnails" / "a.webp").write_bytes(b"webp")
    other = session_root(tmp_path, other_id)
    ensure_layout(other)
    remove_session_dir(tmp_path, session_id)
    assert not root.exists()
    assert other.exists()


def test_orphan_directories_respect_ttl(tmp_path) -> None:
    stale = tmp_path / str(uuid.uuid4())
    fresh = tmp_path / str(uuid.uuid4())
    stale.mkdir()
    fresh.mkdir()
    old = time.time() - 10 * 3600
    os.utime(stale, (old, old))
    now = datetime.now(timezone.utc)
    doomed = orphan_directories(tmp_path, {fresh.name}, now=now, ttl=timedelta(hours=1))
    assert doomed == [stale]


async def test_disk_budget_stops_at_the_cap() -> None:
    budget = DiskBudget(0, 10)
    assert await budget.reserve(6)
    assert await budget.reserve(4)
    assert not await budget.reserve(1)
    assert budget.exhausted
