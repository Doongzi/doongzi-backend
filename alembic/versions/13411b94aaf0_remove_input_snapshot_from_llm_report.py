"""remove_input_snapshot_from_llm_report

Revision ID: 13411b94aaf0
Revises: d4b7c6e5f8a1
Create Date: 2026-04-06 03:56:11.969576

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "13411b94aaf0"
down_revision: Union[str, Sequence[str], None] = "d4b7c6e5f8a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_column("llm_report", "input_snapshot")


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column(
        "llm_report",
        sa.Column(
            "input_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            autoincrement=False,
            nullable=False,
        ),
    )
