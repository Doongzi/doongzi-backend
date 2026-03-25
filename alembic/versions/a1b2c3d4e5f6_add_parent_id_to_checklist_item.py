"""add_parent_id_to_checklist_item

Revision ID: a1b2c3d4e5f6
Revises: 87ccaa2694cc
Create Date: 2026-03-25 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, None] = "87ccaa2694cc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "checklist_item",
        sa.Column("parent_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_checklist_item_parent_id",
        "checklist_item",
        "checklist_item",
        ["parent_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_checklist_item_parent_id", "checklist_item", type_="foreignkey"
    )
    op.drop_column("checklist_item", "parent_id")
