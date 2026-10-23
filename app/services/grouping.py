"""BK-tree candidate search plus union-find clustering.

`cluster_assets` is the replaceable grouping entry point. It only receives
assets the caller has already decided are eligible, so manual locks stay outside.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.services.hashes import hamming, hashes_similar


@dataclass(frozen=True)
class ClusterInput:
    id: uuid.UUID
    phash: int
    dhash: int
    row_index: int
    brand: str = ""


class _Node:
    def __init__(self, index: int, phash: int) -> None:
        self.indices = [index]
        self.phash = phash
        self.children: dict[int, _Node] = {}


class BKTree:
    def __init__(self) -> None:
        self.root: _Node | None = None

    def add(self, index: int, phash: int) -> None:
        if self.root is None:
            self.root = _Node(index, phash)
            return
        node = self.root
        while True:
            distance = hamming(node.phash, phash)
            if distance == 0:
                node.indices.append(index)
                return
            child = node.children.get(distance)
            if child is None:
                node.children[distance] = _Node(index, phash)
                return
            node = child

    def search(self, phash: int, radius: int) -> list[int]:
        if self.root is None:
            return []
        found: list[int] = []

        def walk(node: _Node) -> None:
            distance = hamming(node.phash, phash)
            if distance <= radius:
                found.extend(node.indices)
            low = distance - radius
            high = distance + radius
            for edge, child in node.children.items():
                if low <= edge <= high:
                    walk(child)

        walk(self.root)
        return found


class _UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))
        self.rank = [0] * size

    def find(self, item: int) -> int:
        while self.parent[item] != item:
            self.parent[item] = self.parent[self.parent[item]]
            item = self.parent[item]
        return item

    def union(self, left: int, right: int) -> None:
        ra = self.find(left)
        rb = self.find(right)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            self.parent[ra] = rb
        elif self.rank[ra] > self.rank[rb]:
            self.parent[rb] = ra
        else:
            self.parent[rb] = ra
            self.rank[ra] += 1


def eligible_for_auto_group(
    *,
    retrieval_status: str,
    irrelevant: bool,
    assignment_source: str,
    phash: int | None,
    dhash: int | None,
) -> bool:
    return (
        retrieval_status == "OK"
        and not irrelevant
        and assignment_source != "manual"
        and phash is not None
        and dhash is not None
    )


def processing_chunk_size(row_count: int, *, small_batch: int = 64) -> int:
    """Batch width. Files of 3000 rows or fewer stay on the small batch."""
    if row_count <= 3000:
        return small_batch
    if row_count < 6000:
        return 1000
    if row_count < 12000:
        return 2000
    return 3000


def _similar(
    left: ClusterInput,
    right: ClusterInput,
    *,
    phash_threshold: int,
    phash_loose_threshold: int,
    dhash_threshold: int,
) -> bool:
    return hashes_similar(
        left.phash,
        left.dhash,
        right.phash,
        right.dhash,
        phash_threshold=phash_threshold,
        phash_loose_threshold=phash_loose_threshold,
        dhash_threshold=dhash_threshold,
    )


def _components(
    items: list[ClusterInput],
    *,
    phash_threshold: int,
    phash_loose_threshold: int,
    dhash_threshold: int,
) -> list[list[ClusterInput]]:
    if not items:
        return []
    tree = BKTree()
    for index, item in enumerate(items):
        tree.add(index, item.phash)
    union = _UnionFind(len(items))
    for index, item in enumerate(items):
        for other in tree.search(item.phash, phash_loose_threshold):
            if other <= index:
                continue
            if _similar(
                item,
                items[other],
                phash_threshold=phash_threshold,
                phash_loose_threshold=phash_loose_threshold,
                dhash_threshold=dhash_threshold,
            ):
                union.union(index, other)
    buckets: dict[int, list[ClusterInput]] = {}
    for index, item in enumerate(items):
        buckets.setdefault(union.find(index), []).append(item)
    components: list[list[ClusterInput]] = []
    for members in buckets.values():
        members.sort(key=lambda member: (member.row_index, str(member.id)))
        components.append(members)
    return components


def _clusters_from_components(components: list[list[ClusterInput]]) -> list[list[uuid.UUID]]:
    clusters: list[list[uuid.UUID]] = []
    for members in components:
        if len(members) < 2:
            continue
        ordered = sorted(members, key=lambda member: (member.row_index, str(member.id)))
        clusters.append([member.id for member in ordered])
    clusters.sort(key=lambda ids: (-len(ids), str(ids[0])))
    return clusters


def _cluster_one_brand(
    items: list[ClusterInput],
    *,
    phash_threshold: int,
    phash_loose_threshold: int,
    dhash_threshold: int,
) -> list[list[uuid.UUID]]:
    if len(items) < 2:
        return []
    return _clusters_from_components(
        _components(
            items,
            phash_threshold=phash_threshold,
            phash_loose_threshold=phash_loose_threshold,
            dhash_threshold=dhash_threshold,
        )
    )


def _cluster_brand_in_chunks(
    items: list[ClusterInput],
    *,
    chunk_size: int,
    phash_threshold: int,
    phash_loose_threshold: int,
    dhash_threshold: int,
) -> list[list[uuid.UUID]]:
    """Cluster each slice, then merge slices whose cover hashes are close."""
    ordered = sorted(items, key=lambda item: (item.row_index, str(item.id)))
    components: list[list[ClusterInput]] = []
    for start in range(0, len(ordered), chunk_size):
        components.extend(
            _components(
                ordered[start : start + chunk_size],
                phash_threshold=phash_threshold,
                phash_loose_threshold=phash_loose_threshold,
                dhash_threshold=dhash_threshold,
            )
        )
    if len(components) < 2:
        return _clusters_from_components(components)
    representatives = [component[0] for component in components]
    union = _UnionFind(len(components))
    tree = BKTree()
    for index, representative in enumerate(representatives):
        tree.add(index, representative.phash)
    for index, representative in enumerate(representatives):
        for other in tree.search(representative.phash, phash_loose_threshold):
            if other <= index:
                continue
            if _similar(
                representative,
                representatives[other],
                phash_threshold=phash_threshold,
                phash_loose_threshold=phash_loose_threshold,
                dhash_threshold=dhash_threshold,
            ):
                union.union(index, other)
    merged: dict[int, list[ClusterInput]] = {}
    for index, component in enumerate(components):
        merged.setdefault(union.find(index), []).extend(component)
    return _clusters_from_components(list(merged.values()))


@dataclass(frozen=True)
class DuplicateMember:
    id: uuid.UUID
    source_url: str
    row_index: int
    retrieval_status: str
    assignment_source: str
    irrelevant: bool
    group_id: uuid.UUID | None
    has_hashes: bool


def plan_duplicate_groups(
    members: list[DuplicateMember],
) -> tuple[dict[uuid.UUID, uuid.UUID], list[list[uuid.UUID]]]:
    """Share one group across rows with the same URL.

    Returns existing-group assignments and lists of ids that still need a new group.
    Manual and failed rows are left untouched.
    """
    by_url: dict[str, list[DuplicateMember]] = {}
    for member in members:
        by_url.setdefault(member.source_url, []).append(member)
    join: dict[uuid.UUID, uuid.UUID] = {}
    create: list[list[uuid.UUID]] = []
    for copies in by_url.values():
        eligible = [
            member
            for member in copies
            if member.assignment_source != "manual"
            and not member.irrelevant
            and member.retrieval_status == "OK"
            and member.has_hashes
        ]
        grouped = [member for member in eligible if member.group_id is not None]
        if grouped:
            canonical = min(grouped, key=lambda member: (member.row_index, str(member.id)))
            canonical_group = canonical.group_id
            if canonical_group is None:
                continue
            for member in eligible:
                if member.id != canonical.id and member.group_id != canonical_group:
                    join[member.id] = canonical_group
            continue
        if len(eligible) >= 2:
            ordered = sorted(eligible, key=lambda member: (member.row_index, str(member.id)))
            create.append([member.id for member in ordered])
    return join, create


def cluster_assets(
    items: list[ClusterInput],
    *,
    phash_threshold: int,
    phash_loose_threshold: int,
    dhash_threshold: int,
) -> list[list[uuid.UUID]]:
    """Return clusters of two or more assets. Matching hashes never cross brands."""
    if len(items) < 2:
        return []
    by_brand: dict[str, list[ClusterInput]] = {}
    for item in items:
        by_brand.setdefault(item.brand, []).append(item)
    clusters: list[list[uuid.UUID]] = []
    for brand_items in by_brand.values():
        kwargs = {
            "phash_threshold": phash_threshold,
            "phash_loose_threshold": phash_loose_threshold,
            "dhash_threshold": dhash_threshold,
        }
        if len(brand_items) > 3000:
            clusters.extend(
                _cluster_brand_in_chunks(
                    brand_items,
                    chunk_size=processing_chunk_size(len(brand_items)),
                    **kwargs,
                )
            )
        else:
            clusters.extend(_cluster_one_brand(brand_items, **kwargs))
    clusters.sort(key=lambda ids: (-len(ids), str(ids[0])))
    return clusters
