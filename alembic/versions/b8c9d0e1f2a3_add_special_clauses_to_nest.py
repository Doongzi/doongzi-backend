"""add_special_clauses_to_nest

TD-317 통합 전 브리지 리비전. 이미 이 리비전을 적용한 로컬/개발 환경에서
체인이 깨지지 않도록 유지하며, 실제 동작은 `e1f2a3b4c5d6`에서 idempotent하게
다시 적용된다. 통합으로 다시 합치지 말 것.

Revision ID: b8c9d0e1f2a3
Revises: f2e3a1d54c6b
Create Date: 2026-04-28 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, Sequence[str], None] = "f2e3a1d54c6b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(
        column["name"] == column_name for column in inspector.get_columns(table_name)
    )


def upgrade() -> None:
    """Store legacy clause text on nest before the final TD-317 rename."""
    if not _has_column("nest", "special_clauses"):
        op.add_column(
            "nest",
            sa.Column(
                "special_clauses",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=True,
            ),
        )


def downgrade() -> None:
    if _has_column("nest", "special_clauses"):
        op.drop_column("nest", "special_clauses")
