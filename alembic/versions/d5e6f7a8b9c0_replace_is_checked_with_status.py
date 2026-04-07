"""replace_is_checked_with_status

Revision ID: d5e6f7a8b9c0
Revises: c3d4e5f6a7b8
Create Date: 2026-04-07 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5e6f7a8b9c0"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """is_checked=True 인 rows를 status='SUCCESS'로 갱신 후 is_checked 컬럼 제거."""
    bind = op.get_bind()

    # 1. is_checked=True → status='SUCCESS'
    bind.execute(
        sa.text(
            "UPDATE checklist_status SET status = 'SUCCESS' WHERE is_checked = true"
        )
    )

    # 2. status NOT NULL 제약 적용 (이미 모든 rows에 값이 있으므로)
    op.alter_column(
        "checklist_status",
        "status",
        existing_type=sa.String(10),
        nullable=False,
    )

    # 3. is_checked 컬럼 제거
    op.drop_column("checklist_status", "is_checked")


def downgrade() -> None:
    """is_checked 컬럼 복원."""
    op.add_column(
        "checklist_status",
        sa.Column(
            "is_checked",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.execute("UPDATE checklist_status SET is_checked = true WHERE status = 'SUCCESS'")
    op.alter_column(
        "checklist_status",
        "status",
        existing_type=sa.String(10),
        nullable=True,
    )
