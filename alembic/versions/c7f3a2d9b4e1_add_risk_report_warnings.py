"""add_risk_report_warnings

Revision ID: c7f3a2d9b4e1
Revises: f4c9a8d2e1b6
Create Date: 2026-05-29 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "c7f3a2d9b4e1"
down_revision: Union[str, Sequence[str], None] = "f4c9a8d2e1b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "underwater_risk_report",
        sa.Column(
            "warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
            comment="분석 시 주의 안내 문구",
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("underwater_risk_report", "warnings")
