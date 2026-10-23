from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.status import AssignmentSource, RetrievalStatus, SessionStatus
from app.core.time import utcnow
from app.db.base import Base


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default=SessionStatus.CREATED)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    source_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    url_column: Mapped[str | None] = mapped_column(String(256), nullable=True)
    brand_column: Mapped[str | None] = mapped_column(String(256), nullable=True)
    asset_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    grouped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    assets: Mapped[list[Asset]] = relationship(back_populates="session")
    groups: Mapped[list[Group]] = relationship(back_populates="session")


class Group(Base):
    __tablename__ = "groups"
    __table_args__ = (Index("ix_groups_session_count", "session_id", "asset_count"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    representative_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("assets.id", ondelete="SET NULL", use_alter=True, name="fk_groups_representative_asset"),
        nullable=True,
    )
    created_by: Mapped[str] = mapped_column(String(16), nullable=False, default="auto")
    asset_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    session: Mapped[Session] = relationship(back_populates="groups")


class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (
        Index("ix_assets_session_status_row", "session_id", "retrieval_status", "row_index"),
        Index("ix_assets_session_group", "session_id", "group_id"),
        Index("ix_assets_session_row", "session_id", "row_index"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    platform: Mapped[str] = mapped_column(String(32), nullable=False, default="generic")
    media_type: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    retrieval_status: Mapped[str] = mapped_column(String(32), nullable=False, default=RetrievalStatus.PENDING)
    retrieval_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    local_thumbnail_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    phash: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    dhash: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("groups.id", ondelete="SET NULL"), nullable=True
    )
    assignment_source: Mapped[str] = mapped_column(String(16), nullable=False, default=AssignmentSource.NONE)
    irrelevant: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    faulty: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    row_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source_columns: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False, default=dict)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    session: Mapped[Session] = relationship(back_populates="assets")
    group: Mapped[Group | None] = relationship(foreign_keys=[group_id])


class ManualDecision(Base):
    __tablename__ = "manual_decisions"
    __table_args__ = (Index("ix_manual_decisions_session", "session_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    from_group_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    to_group_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
