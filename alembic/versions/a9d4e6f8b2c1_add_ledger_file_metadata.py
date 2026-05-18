"""add_ledger_file_metadata

Revision ID: a9d4e6f8b2c1
Revises: c7d8e9f0a1b2
Create Date: 2026-05-08 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a9d4e6f8b2c1"
down_revision: Union[str, Sequence[str], None] = "c7d8e9f0a1b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


ledger_type_enum = sa.Enum(
    "EXCLUSIVE",
    "TITLE",
    "GENERAL",
    "MULTI_FAMILY",
    "SUMMARY_TITLE",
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


def _has_column(table_name: str, column_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return any(
        column["name"] == column_name for column in inspector.get_columns(table_name)
    )


def _ensure_column(table_name: str, column: sa.Column) -> None:
    if not _has_column(table_name, column.name):
        op.add_column(table_name, column)


def upgrade() -> None:
    """Upgrade schema."""
    _ensure_column(
        "file",
        sa.Column("ledger_type", ledger_type_enum, nullable=True),
    )
    _ensure_column(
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
    if _has_column("file", "file_role"):
        op.drop_column("file", "file_role")
    if _has_column("file", "ledger_type"):
        op.drop_column("file", "ledger_type")
