"""add_worker_id_and_timeout_to_issuance_task

Revision ID: a8d3f1b2c4e5
Revises: fdbf54e5702d
Create Date: 2026-04-17 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a8d3f1b2c4e5"
down_revision: Union[str, Sequence[str], None] = "fdbf54e5702d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # IssuanceTask에 worker_id 컬럼 추가
    op.add_column(
        "issuance_task",
        sa.Column("worker_id", sa.String(), nullable=True),
    )
    # IssuanceErrorCodeEnum에 TIMEOUT 값 추가 (native_enum=False이므로 DB 타입 변경 불필요)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("issuance_task", "worker_id")
