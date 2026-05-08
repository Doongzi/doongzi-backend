"""add_visible_to_user_at_to_issuance_task

Revision ID: f0a1b2c3d4e5
Revises: eec1b8ce64ed
Create Date: 2026-05-07 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f0a1b2c3d4e5"
down_revision: Union[str, Sequence[str], None] = "eec1b8ce64ed"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "issuance_task",
        sa.Column("visible_to_user_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        """
        UPDATE issuance_task
        SET visible_to_user_at = created_at
        WHERE triggered_by IN ('MANUAL', 'MANUAL_UPLOAD')
          AND visible_to_user_at IS NULL
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("issuance_task", "visible_to_user_at")
