import uuid

from app.core.config import Settings
from app.services.grouping import (
    BKTree,
    ClusterInput,
    _cluster_brand_in_chunks,
    cluster_assets,
    eligible_for_auto_group,
    processing_chunk_size,
)
from app.services.hashes import hamming, hashes_similar, to_signed, to_unsigned


def test_signed_hash_roundtrip() -> None:
    value = (1 << 64) - 1
    signed = to_signed(value)
    assert signed < 0
    assert to_unsigned(signed) == value
    assert hamming(signed, 0) == 64


def test_similarity_rules() -> None:
    kwargs = {"phash_threshold": 10, "phash_loose_threshold": 14, "dhash_threshold": 10}
    near = (1 << 8) - 1
    loose = (1 << 12) - 1
    far = (1 << 20) - 1
    assert hashes_similar(0, 0, near, far, **kwargs)
    assert hashes_similar(0, 0, loose, 0, **kwargs)
    assert not hashes_similar(0, 0, loose, far, **kwargs)
    assert not hashes_similar(0, 0, far, 0, **kwargs)


def test_bktree_matches_brute_force() -> None:
    import random

    rng = random.Random(0)
    hashes = [rng.getrandbits(64) for _ in range(120)]
    tree = BKTree()
    for index, value in enumerate(hashes):
        tree.add(index, value)
    radius = 8
    for index, value in enumerate(hashes):
        found = set(tree.search(value, radius))
        expected = {other for other, candidate in enumerate(hashes) if hamming(value, candidate) <= radius}
        assert found == expected


def test_transitive_cluster() -> None:
    first = uuid.uuid4()
    second = uuid.uuid4()
    third = uuid.uuid4()
    distant = uuid.uuid4()
    # A~B and B~C by 10 bits, while A and C differ by 20 and are not a direct match.
    items = [
        ClusterInput(first, 0, 0, 1),
        ClusterInput(second, (1 << 10) - 1, 0, 2),
        ClusterInput(third, (1 << 20) - 1, 0, 3),
        ClusterInput(distant, ((1 << 32) - 1) << 32, 0, 4),
    ]
    clusters = cluster_assets(
        items,
        phash_threshold=10,
        phash_loose_threshold=14,
        dhash_threshold=10,
    )
    assert clusters == [[first, second, third]]


def test_identical_hashes_group_and_singletons_do_not() -> None:
    left = uuid.uuid4()
    right = uuid.uuid4()
    alone = uuid.uuid4()
    clusters = cluster_assets(
        [
            ClusterInput(left, 5, 5, 2),
            ClusterInput(alone, ((1 << 40) - 1) << 12, 9, 1),
            ClusterInput(right, 5, 5, 3),
        ],
        phash_threshold=10,
        phash_loose_threshold=14,
        dhash_threshold=10,
    )
    assert clusters == [[left, right]]


def test_identical_hashes_do_not_cross_brands() -> None:
    nike_a = uuid.uuid4()
    nike_b = uuid.uuid4()
    adidas = uuid.uuid4()
    clusters = cluster_assets(
        [
            ClusterInput(nike_a, 5, 5, 1, "nike"),
            ClusterInput(adidas, 5, 5, 2, "adidas"),
            ClusterInput(nike_b, 5, 5, 3, "nike"),
        ],
        phash_threshold=10,
        phash_loose_threshold=14,
        dhash_threshold=10,
    )
    assert clusters == [[nike_a, nike_b]]


def test_manual_assets_are_not_eligible() -> None:
    assert eligible_for_auto_group(
        retrieval_status="OK",
        irrelevant=False,
        assignment_source="auto",
        phash=1,
        dhash=1,
    )
    assert not eligible_for_auto_group(
        retrieval_status="OK",
        irrelevant=False,
        assignment_source="manual",
        phash=1,
        dhash=1,
    )
    assert not eligible_for_auto_group(
        retrieval_status="OK",
        irrelevant=True,
        assignment_source="none",
        phash=1,
        dhash=1,
    )
    assert not eligible_for_auto_group(
        retrieval_status="BLOCKED",
        irrelevant=False,
        assignment_source="none",
        phash=None,
        dhash=None,
    )


def test_chunk_size_ladder() -> None:
    assert processing_chunk_size(3000) == 64
    assert processing_chunk_size(3001) == 1000
    assert processing_chunk_size(5999) == 1000
    assert processing_chunk_size(6000) == 2000
    assert processing_chunk_size(11999) == 2000
    assert processing_chunk_size(12000) == 3000


def test_distance_three_groups_and_four_does_not() -> None:
    anchor = uuid.uuid4()
    close = uuid.uuid4()
    apart = uuid.uuid4()
    clusters = cluster_assets(
        [
            ClusterInput(anchor, 0, 0, 1),
            ClusterInput(close, 0b111, 0, 2),
            ClusterInput(apart, 0b11110000, 0, 3),
        ],
        phash_threshold=Settings.model_fields["phash_threshold"].default,
        phash_loose_threshold=Settings.model_fields["phash_loose_threshold"].default,
        dhash_threshold=Settings.model_fields["dhash_threshold"].default,
    )
    assert clusters == [[anchor, close]]


def test_chunk_merge_joins_covers_across_slices() -> None:
    left = uuid.uuid4()
    far = uuid.uuid4()
    right = uuid.uuid4()
    clusters = _cluster_brand_in_chunks(
        [
            ClusterInput(left, 0, 0, 1, "nike"),
            ClusterInput(far, (1 << 20) - 1, 0, 2, "nike"),
            ClusterInput(right, 0, 0, 3, "nike"),
        ],
        chunk_size=2,
        phash_threshold=3,
        phash_loose_threshold=3,
        dhash_threshold=10,
    )
    assert clusters == [[left, right]]
