"""merge heads

Revision ID: 8e25f07cddd7
Revises: 3e6a86386096, a6b4e5f0663f
Create Date: 2026-04-08 00:00:00.000000

"""

from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "8e25f07cddd7"
down_revision: Union[str, Sequence[str], None] = ("3e6a86386096", "a6b4e5f0663f")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Merge two heads."""
    pass


def downgrade() -> None:
    """Split merge."""
    pass
