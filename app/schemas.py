from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class SessionSummary(BaseModel):
    id: uuid.UUID
    status: str
    filename: str
    asset_count: int
    processed_count: int
    failed_count: int
    grouped_count: int
    pending_count: int
    processing_count: int
    ok_count: int
    error: str | None
    expires_at: datetime
    counts_by_status: dict[str, int]
    url_column: str | None = None
    brand_column: str | None = None


class HeaderPreview(BaseModel):
    headers: list[str]
    url_column: str | None
    brand_column: str | None
    resumes: bool = False


class AssetCard(BaseModel):
    id: uuid.UUID
    source_url: str
    platform: str
    media_type: str
    retrieval_status: str
    retrieval_error: str | None
    group_id: uuid.UUID | None
    group_name: str | None
    assignment_source: str
    irrelevant: bool
    faulty: bool = False
    row_index: int
    ocr_text: str | None
    thumbnail_url: str | None
    brand: str = ""


class GroupCard(BaseModel):
    id: uuid.UUID
    name: str
    asset_count: int
    representative_asset_id: uuid.UUID | None
    thumbnail_url: str | None
    created_by: str


class FeedItem(BaseModel):
    kind: Literal["group", "asset"]
    group: GroupCard | None = None
    asset: AssetCard | None = None


class FeedPage(BaseModel):
    items: list[FeedItem]
    next_cursor: str | None


class AssetPage(BaseModel):
    items: list[AssetCard]
    next_cursor: str | None


class GroupPage(BaseModel):
    items: list[GroupCard]
    next_cursor: str | None


class MoveRequest(BaseModel):
    group_id: uuid.UUID | None = None
    new_group_name: str | None = Field(default=None, max_length=120)


class NameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class BrandChip(BaseModel):
    name: str
    asset_count: int
    group_count: int


class StackCard(BaseModel):
    id: uuid.UUID
    name: str
    asset_count: int
    representative_asset_id: uuid.UUID | None
    thumbnail_url: str | None
    created_by: str
    members: list[AssetCard]


class BrandBox(BaseModel):
    brand: str
    brands: list[BrandChip]
    stacks: list[StackCard]
    loose: list[AssetCard]


class AssetDetail(BaseModel):
    id: uuid.UUID
    source_url: str
    thumbnail_url: str | None
    row_index: int
    faulty: bool
    source_columns: dict[str, str]


class FaultyRequest(BaseModel):
    faulty: bool


class MoveOp(BaseModel):
    asset_id: uuid.UUID
    group_id: uuid.UUID | None = None
    brand: str | None = Field(default=None, max_length=200)


class MoveBatchRequest(BaseModel):
    moves: list[MoveOp] = Field(min_length=1, max_length=500)


class MoveBatchResult(BaseModel):
    applied: int


class MergeRequest(BaseModel):
    target_group_id: uuid.UUID


class MergeResult(BaseModel):
    merged: int
