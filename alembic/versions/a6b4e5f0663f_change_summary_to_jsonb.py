"""change_summary_to_jsonb

Revision ID: a6b4e5f0663f
Revises: 13411b94aaf0
Create Date: 2026-04-06 23:34:33.042713

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'a6b4e5f0663f'
down_revision: Union[str, Sequence[str], None] = '13411b94aaf0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.alter_column('llm_report', 'summary',
               existing_type=sa.TEXT(),
               type_=postgresql.JSONB(astext_type=sa.Text()),
               existing_nullable=True,
               postgresql_using='summary::jsonb')


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column('llm_report', 'summary',
               existing_type=postgresql.JSONB(astext_type=sa.Text()),
               type_=sa.TEXT(),
               existing_nullable=True)
