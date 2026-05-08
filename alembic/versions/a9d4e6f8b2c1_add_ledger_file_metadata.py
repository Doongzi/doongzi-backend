"""add_ledger_file_metadata

Revision ID: a9d4e6f8b2c1
Revises: f0a1b2c3d4e5
Create Date: 2026-05-08 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a9d4e6f8b2c1"
down_revision: Union[str, Sequence[str], None] = "f0a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


ledger_type_enum = sa.Enum(
    "EXCLUSIVE",
    "TITLE",
    "GENERAL",
    "MULTI_FAMILY",
    "DORMITORY",
    name="ledgertypeenum",
    native_enum=False,
    length=20,
)
file_role_enum = sa.Enum(
    "PRIMARY",
    "ANALYSIS",
    name="fileroleenum",
    native_enum=False,
    length=20,
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "file",
        sa.Column("ledger_type", ledger_type_enum, nullable=True),
    )
    op.add_column(
        "file",
        sa.Column(
            "file_role",
            file_role_enum,
            server_default="PRIMARY",
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("file", "file_role")
    op.drop_column("file", "ledger_type")
