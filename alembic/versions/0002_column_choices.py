"""Store the chosen URL and brand columns on a session."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_column_choices"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("url_column", sa.String(length=256), nullable=True))
    op.add_column("sessions", sa.Column("brand_column", sa.String(length=256), nullable=True))


def downgrade() -> None:
    op.drop_column("sessions", "brand_column")
    op.drop_column("sessions", "url_column")
