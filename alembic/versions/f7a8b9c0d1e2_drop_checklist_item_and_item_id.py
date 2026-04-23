"""drop_checklist_item_and_item_id

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-04-07 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f7a8b9c0d1e2"
down_revision: Union[str, Sequence[str], None] = "e6f7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    # checklist_status.item_id FK 이름 조회 후 제거
    fk_row = bind.execute(
        sa.text(
            """
            SELECT conname FROM pg_constraint
            WHERE conrelid = 'checklist_status'::regclass
              AND contype = 'f'
              AND conname LIKE '%item_id%'
            """
        )
    ).fetchone()
    if fk_row:
        op.drop_constraint(fk_row[0], "checklist_status", type_="foreignkey")

    op.drop_column("checklist_status", "item_id")

    # checklist_item self-referencing FK 이름 조회 후 제거
    self_fk_row = bind.execute(
        sa.text(
            """
            SELECT conname FROM pg_constraint
            WHERE conrelid = 'checklist_item'::regclass
              AND contype = 'f'
            """
        )
    ).fetchone()
    if self_fk_row:
        op.drop_constraint(self_fk_row[0], "checklist_item", type_="foreignkey")

    op.drop_table("checklist_item")


def downgrade() -> None:
    op.create_table(
        "checklist_item",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("stage", sa.String(), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("priority", sa.String(), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["checklist_item.id"],
            ondelete="SET NULL",
            name="checklist_item_parent_id_fkey",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.add_column(
        "checklist_status",
        sa.Column("item_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "checklist_status_item_id_fkey",
        "checklist_status",
        "checklist_item",
        ["item_id"],
        ["id"],
        ondelete="CASCADE",
    )
