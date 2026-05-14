"""add_registry_reissue_fields_to_issuance_task

Revision ID: b6c7d8e9f0a1
Revises: f0a1b2c3d4e5
Create Date: 2026-05-11 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b6c7d8e9f0a1"
down_revision: Union[str, Sequence[str], None] = "f0a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "issuance_task", sa.Column("previous_file_id", sa.UUID(), nullable=True)
    )
    op.add_column(
        "issuance_task", sa.Column("previous_report_id", sa.UUID(), nullable=True)
    )
    op.add_column(
        "issuance_task", sa.Column("source_status_id", sa.UUID(), nullable=True)
    )
    op.add_column(
        "issuance_task",
        sa.Column("source_item_key", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "issuance_task",
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "issuance_task",
        sa.Column(
            "change_status",
            sa.Enum(
                "PENDING",
                "UNCHANGED",
                "CHANGED",
                "FAILED",
                name="registrychangestatusenum",
                native_enum=False,
                length=20,
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "issuance_task",
        sa.Column("change_checked_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_foreign_key(
        "fk_issuance_task_previous_file_id_file",
        "issuance_task",
        "file",
        ["previous_file_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_issuance_task_previous_report_id_llm_report",
        "issuance_task",
        "llm_report",
        ["previous_report_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_issuance_task_source_status_id_checklist_status",
        "issuance_task",
        "checklist_status",
        ["source_status_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_issuance_task_nest_document_active",
        "issuance_task",
        ["nest_id", "document_type", "status"],
    )
    op.create_index(
        "ix_issuance_task_source_status_id",
        "issuance_task",
        ["source_status_id"],
    )

    op.execute(
        """
        UPDATE issuance_task
        SET issued_at = visible_to_user_at
        WHERE status = 'SUCCESS'
          AND visible_to_user_at IS NOT NULL
          AND issued_at IS NULL
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_issuance_task_source_status_id", table_name="issuance_task")
    op.drop_index("ix_issuance_task_nest_document_active", table_name="issuance_task")

    op.drop_constraint(
        "fk_issuance_task_source_status_id_checklist_status",
        "issuance_task",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_issuance_task_previous_report_id_llm_report",
        "issuance_task",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_issuance_task_previous_file_id_file",
        "issuance_task",
        type_="foreignkey",
    )

    op.drop_column("issuance_task", "change_checked_at")
    op.drop_column("issuance_task", "change_status")
    op.drop_column("issuance_task", "issued_at")
    op.drop_column("issuance_task", "source_item_key")
    op.drop_column("issuance_task", "source_status_id")
    op.drop_column("issuance_task", "previous_report_id")
    op.drop_column("issuance_task", "previous_file_id")
