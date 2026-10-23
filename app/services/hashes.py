"""Perceptual hash helpers. Values are stored as signed 64-bit integers."""

from __future__ import annotations

SIGNED_MASK = (1 << 63) - 1
FULL_MASK = (1 << 64) - 1


def to_signed(value: int) -> int:
    value &= FULL_MASK
    if value > SIGNED_MASK:
        return value - (1 << 64)
    return value


def to_unsigned(value: int) -> int:
    return value & FULL_MASK


def hamming(left: int, right: int) -> int:
    return (to_unsigned(left) ^ to_unsigned(right)).bit_count()


def hashes_similar(
    phash_a: int,
    dhash_a: int,
    phash_b: int,
    dhash_b: int,
    *,
    phash_threshold: int,
    phash_loose_threshold: int,
    dhash_threshold: int,
) -> bool:
    """Primary match is pHash. A slightly looser pHash still matches when dHash agrees."""
    distance = hamming(phash_a, phash_b)
    if distance <= phash_threshold:
        return True
    if distance <= phash_loose_threshold and hamming(dhash_a, dhash_b) <= dhash_threshold:
        return True
    return False


def to_hex(value: int | None) -> str | None:
    if value is None:
        return None
    return f"{to_unsigned(value):016x}"
