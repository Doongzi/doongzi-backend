"""make_insurance_columns_nullable_in_underwater_risk_report

Revision ID: 81a46c879fed
Revises: eec1b8ce64ed
Create Date: 2026-05-06 11:17:24.180713

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "81a46c879fed"
down_revision: Union[str, Sequence[str], None] = "eec1b8ce64ed"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(
        "underwater_risk_report",
        "insurance_eligible",
        existing_type=sa.BOOLEAN(),
        nullable=True,
        comment="보증보험 가입 요건 충족 여부 (NULL=미확인, True=가능, False=불가)",
        existing_comment="보증보험 가입 요건 충족 여부",
        existing_server_default=sa.text("false"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column(
        "underwater_risk_report",
        "insurance_eligible",
        existing_type=sa.BOOLEAN(),
        nullable=False,
        comment="보증보험 가입 요건 충족 여부",
        existing_comment="보증보험 가입 요건 충족 여부 (NULL=미확인, True=가능, False=불가)",
        existing_server_default=sa.text("false"),
    )
