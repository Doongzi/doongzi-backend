"""extend_issuance_triggered_by_length_for_manual_upload

Revision ID: 2a4f9d1c6b3e
Revises: 1f308e84ad62
Create Date: 2026-04-14 09:11:43.739660

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "2a4f9d1c6b3e"
down_revision: Union[str, Sequence[str], None] = "1f308e84ad62"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


old_triggered_by_enum = sa.Enum(
    "AUTO",
    "MANUAL",
    name="issuancetriggeredbyenum",
    native_enum=False,
    length=10,
)
new_triggered_by_enum = sa.Enum(
    "AUTO",
    "MANUAL",
    "MANUAL_UPLOAD",
    name="issuancetriggeredbyenum",
    native_enum=False,
    length=20,
)


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(
        "issuance_task",
        "triggered_by",
        existing_type=old_triggered_by_enum,
        type_=new_triggered_by_enum,
        existing_nullable=False,
        existing_server_default="AUTO",
    )


def downgrade() -> None:
    """Downgrade schema."""
    count = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT COUNT(*) FROM issuance_task WHERE triggered_by = 'MANUAL_UPLOAD'"
            )
        )
        .scalar()
    )
    if count:
        raise RuntimeError(
            f"Cannot downgrade: {count} MANUAL_UPLOAD rows exist in issuance_task"
        )
    op.alter_column(
        "issuance_task",
        "triggered_by",
        existing_type=new_triggered_by_enum,
        type_=old_triggered_by_enum,
        existing_nullable=False,
        existing_server_default="AUTO",
    )
