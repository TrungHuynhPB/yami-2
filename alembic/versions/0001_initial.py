"""Initial session, asset, group, and decision tables."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("filename", sa.String(length=512), nullable=False),
        sa.Column("source_path", sa.Text(), nullable=True),
        sa.Column("asset_count", sa.Integer(), nullable=False),
        sa.Column("processed_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("grouped_count", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "groups",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("representative_asset_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.String(length=16), nullable=False),
        sa.Column("asset_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_groups_session_count", "groups", ["session_id", "asset_count"])
    op.create_table(
        "assets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("platform", sa.String(length=32), nullable=False),
        sa.Column("media_type", sa.String(length=16), nullable=False),
        sa.Column("retrieval_status", sa.String(length=32), nullable=False),
        sa.Column("retrieval_error", sa.Text(), nullable=True),
        sa.Column("local_thumbnail_path", sa.Text(), nullable=True),
        sa.Column("phash", sa.BigInteger(), nullable=True),
        sa.Column("dhash", sa.BigInteger(), nullable=True),
        sa.Column("ocr_text", sa.Text(), nullable=True),
        sa.Column("group_id", sa.Uuid(), nullable=True),
        sa.Column("assignment_source", sa.String(length=16), nullable=False),
        sa.Column("irrelevant", sa.Boolean(), nullable=False),
        sa.Column("row_index", sa.Integer(), nullable=False),
        sa.Column("source_columns", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["groups.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_assets_session_group", "assets", ["session_id", "group_id"])
    op.create_index("ix_assets_session_row", "assets", ["session_id", "row_index"])
    op.create_index("ix_assets_session_status_row", "assets", ["session_id", "retrieval_status", "row_index"])
    op.create_foreign_key(
        "fk_groups_representative_asset",
        "groups",
        "assets",
        ["representative_asset_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_table(
        "manual_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("from_group_id", sa.Uuid(), nullable=True),
        sa.Column("to_group_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id"], ["sessions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_manual_decisions_session", "manual_decisions", ["session_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_manual_decisions_session", table_name="manual_decisions")
    op.drop_table("manual_decisions")
    op.drop_constraint("fk_groups_representative_asset", "groups", type_="foreignkey")
    op.drop_index("ix_assets_session_status_row", table_name="assets")
    op.drop_index("ix_assets_session_row", table_name="assets")
    op.drop_index("ix_assets_session_group", table_name="assets")
    op.drop_table("assets")
    op.drop_index("ix_groups_session_count", table_name="groups")
    op.drop_table("groups")
    op.drop_table("sessions")
