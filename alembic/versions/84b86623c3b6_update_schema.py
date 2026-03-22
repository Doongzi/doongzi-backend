"""update_schema

Revision ID: 84b86623c3b6
Revises: 68c1a36d33d3
Create Date: 2026-03-22 07:10:36.914710

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "84b86623c3b6"
down_revision: Union[str, Sequence[str], None] = "68c1a36d33d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column(
        "issuance_task",
        "error_code",
        existing_type=sa.VARCHAR(length=19),
        type_=sa.Enum(
            "DUPLICATE_PAYMENT",
            "STALE_PENDING",
            "AUTOMATION_FAILED",
            "UPLOAD_FAILED",
            "SAVE_FAILED",
            "DISPATCH_FAILED",
            "UNKNOWN",
            name="issuanceerrorcodeenum",
            native_enum=False,
        ),
        existing_nullable=True,
    )

    # OTHERS is a lookup-table seed change, so keep it in this revision manually.
    op.execute(
        """
        UPDATE property_type
        SET name = U&'\\AE30\\D0C0'
        WHERE code = 'OTHERS'
        """
    )
    op.execute(
        """
        INSERT INTO property_type (code, name)
        SELECT 'OTHERS', U&'\\AE30\\D0C0'
        WHERE NOT EXISTS (
            SELECT 1
            FROM property_type
            WHERE code = 'OTHERS'
        )
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        """
        DELETE FROM property_type AS pt
        WHERE pt.code = 'OTHERS'
          AND NOT EXISTS (
              SELECT 1
              FROM nest AS n
              WHERE n.type_id = pt.id
          )
        """
    )

    op.alter_column(
        "issuance_task",
        "error_code",
        existing_type=sa.Enum(
            "DUPLICATE_PAYMENT",
            "STALE_PENDING",
            "AUTOMATION_FAILED",
            "UPLOAD_FAILED",
            "SAVE_FAILED",
            "DISPATCH_FAILED",
            "UNKNOWN",
            name="issuanceerrorcodeenum",
            native_enum=False,
        ),
        type_=sa.VARCHAR(length=19),
        existing_nullable=True,
    )
