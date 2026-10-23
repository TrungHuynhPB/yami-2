"""Remember which creatives were marked faulty."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_faulty"
down_revision: str | None = "0002_column_choices"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assets", sa.Column("faulty", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("assets", "faulty")
