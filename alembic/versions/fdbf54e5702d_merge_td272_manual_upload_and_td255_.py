"""merge_td272_manual_upload_and_td255_clause_tables

Revision ID: fdbf54e5702d
Revises: 2a4f9d1c6b3e, 7b3e12217a5a
Create Date: 2026-04-16 01:52:30.053403

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fdbf54e5702d'
down_revision: Union[str, Sequence[str], None] = ('2a4f9d1c6b3e', '7b3e12217a5a')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
