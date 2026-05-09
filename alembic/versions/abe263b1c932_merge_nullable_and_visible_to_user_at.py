"""merge_nullable_and_visible_to_user_at

Revision ID: abe263b1c932
Revises: 81a46c879fed, f0a1b2c3d4e5
Create Date: 2026-05-09 14:23:59.508093

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'abe263b1c932'
down_revision: Union[str, Sequence[str], None] = ('81a46c879fed', 'f0a1b2c3d4e5')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
