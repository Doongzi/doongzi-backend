"""merge_ledger_and_nullable_heads

Revision ID: e8a3f1d57c20
Revises: a9d4e6f8b2c1, abe263b1c932
Create Date: 2026-05-21 00:00:00.000000

"""

from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "e8a3f1d57c20"
down_revision: Union[str, Sequence[str], None] = ("a9d4e6f8b2c1", "abe263b1c932")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Merge two heads."""
    pass


def downgrade() -> None:
    """Split merge."""
    pass
