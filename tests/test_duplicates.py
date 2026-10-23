import uuid

from app.db.models import Asset
from app.services.grouping import DuplicateMember, plan_duplicate_groups
from app.services.pipeline import representative_ids, reused_outcome


def test_one_representative_per_duplicate_url() -> None:
    first = uuid.uuid4()
    second = uuid.uuid4()
    other = uuid.uuid4()
    chosen = representative_ids(
        [
            (second, "https://cdn.example/a.jpg", 2),
            (other, "https://cdn.example/b.jpg", 3),
            (first, "https://cdn.example/a.jpg", 1),
        ],
        limit=64,
    )
    assert chosen == [first, other]


def test_reused_outcome_copies_hashes_without_recomputing() -> None:
    template = Asset(
        session_id=uuid.uuid4(),
        source_url="https://cdn.example/a.jpg",
        retrieval_status="OK",
        retrieval_error=None,
        media_type="image",
        phash=11,
        dhash=22,
        local_thumbnail_path="/data/sessions/a.webp",
        ocr_text="sale",
        row_index=1,
    )
    duplicate_id = uuid.uuid4()
    outcome = reused_outcome(duplicate_id, template)
    assert outcome.asset_id == duplicate_id
    assert outcome.status == "OK"
    assert outcome.phash == 11
    assert outcome.dhash == 22
    assert outcome.thumbnail_path == "/data/sessions/a.webp"
    assert outcome.ocr_text == "sale"


def test_duplicate_urls_share_one_group_across_brands() -> None:
    nike = uuid.uuid4()
    adidas = uuid.uuid4()
    join, create = plan_duplicate_groups(
        [
            DuplicateMember(nike, "https://cdn.example/a.jpg", 1, "OK", "none", False, None, True),
            DuplicateMember(adidas, "https://cdn.example/a.jpg", 2, "OK", "none", False, None, True),
        ]
    )
    assert join == {}
    assert create == [[nike, adidas]]


def test_duplicate_joins_the_canonical_group_and_skips_manual() -> None:
    canonical = uuid.uuid4()
    copy = uuid.uuid4()
    manual = uuid.uuid4()
    group_id = uuid.uuid4()
    join, create = plan_duplicate_groups(
        [
            DuplicateMember(canonical, "https://cdn.example/a.jpg", 1, "OK", "auto", False, group_id, True),
            DuplicateMember(copy, "https://cdn.example/a.jpg", 2, "OK", "none", False, None, True),
            DuplicateMember(manual, "https://cdn.example/a.jpg", 3, "OK", "manual", False, None, True),
        ]
    )
    assert join == {copy: group_id}
    assert create == []
