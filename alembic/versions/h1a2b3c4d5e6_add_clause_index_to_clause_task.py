"""add_clause_index_to_clause_task

Revision ID: h1a2b3c4d5e6
Revises: g8b9c0d1e2f3
Create Date: 2026-04-18 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "h1a2b3c4d5e6"
down_revision: Union[str, None] = "07ec3c850534"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "clause_task",
        sa.Column("clause_index", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("clause_task", "clause_index")
