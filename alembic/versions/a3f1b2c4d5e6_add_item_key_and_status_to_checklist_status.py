"""add_item_key_and_status_to_checklist_status

Revision ID: a3f1b2c4d5e6
Revises: fecbd0a281d1
Create Date: 2026-04-07 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3f1b2c4d5e6"
down_revision: Union[str, Sequence[str], None] = "fecbd0a281d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_STATUS_ENUM = sa.Enum(
    "LOCKED",
    "TODO",
    "SUCCESS",
    name="checkliststatusenum",
    native_enum=False,
    length=10,
)


def upgrade() -> None:
    """Upgrade schema.

    item_key, status 컬럼을 nullable로 추가한다.
    - item_key: 팩토리 파이프라인 기반 항목 식별 키 (Step 3에서 backfill 후 NOT NULL 전환)
    - status: 체크리스트 진행 상태 LOCKED/TODO/SUCCESS (Step 3에서 backfill 후 NOT NULL 전환)
    """
    op.add_column(
        "checklist_status",
        sa.Column("item_key", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "checklist_status",
        sa.Column("status", _STATUS_ENUM, nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("checklist_status", "status")
    op.drop_column("checklist_status", "item_key")
