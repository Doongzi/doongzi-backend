"""repair_head_schema_drift

Revision ID: c7d8e9f0a1b2
Revises: b6c7d8e9f0a1
Create Date: 2026-05-15 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "c7d8e9f0a1b2"
down_revision: Union[str, Sequence[str], None] = "b6c7d8e9f0a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


CONTRACT_ANALYZE = "CONTRACT_ANALYZE"
REMOVED_ITEM_KEYS = ("CONTRACT_UPLOAD", "CONTRACT_CHECK")
CLAUSE_TASK_INDEX_NAME = "ix_clause_task_nest_text_created"
LEGACY_CLAUSE_TASK_INDEX_NAME = "ix_clause_task_nest_input_created"


def _inspector() -> sa.Inspector:
    return sa.inspect(op.get_bind())


def _has_table(table_name: str) -> bool:
    return table_name in _inspector().get_table_names()


def _has_column(table_name: str, column_name: str) -> bool:
    if not _has_table(table_name):
        return False
    return any(
        column["name"] == column_name for column in _inspector().get_columns(table_name)
    )


def _has_index(table_name: str, index_name: str) -> bool:
    if not _has_table(table_name):
        return False
    return any(
        index["name"] == index_name for index in _inspector().get_indexes(table_name)
    )


def _has_foreign_key(
    table_name: str,
    constrained_columns: Sequence[str],
    referred_table: str,
) -> bool:
    if not _has_table(table_name):
        return False

    constrained = list(constrained_columns)
    return any(
        fk.get("constrained_columns") == constrained
        and fk.get("referred_table") == referred_table
        for fk in _inspector().get_foreign_keys(table_name)
    )


def _ensure_column(table_name: str, column: sa.Column) -> None:
    if not _has_column(table_name, column.name):
        op.add_column(table_name, column)


def _ensure_boolean_not_null(table_name: str, column_name: str) -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            f"""
            UPDATE "{table_name}"
            SET {column_name} = false
            WHERE {column_name} IS NULL
            """
        )
    )
    op.alter_column(
        table_name,
        column_name,
        existing_type=sa.Boolean(),
        nullable=False,
        server_default=sa.text("false"),
    )


def _repair_nest_clauses() -> None:
    bind = op.get_bind()
    has_clauses = _has_column("nest", "clauses")
    has_special_clauses = _has_column("nest", "special_clauses")

    if not has_clauses and has_special_clauses:
        op.alter_column("nest", "special_clauses", new_column_name="clauses")
    elif not has_clauses:
        op.add_column(
            "nest",
            sa.Column(
                "clauses",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=True,
            ),
        )
    elif has_special_clauses:
        bind.execute(
            sa.text(
                """
                UPDATE nest
                SET clauses = COALESCE(clauses, special_clauses)
                WHERE special_clauses IS NOT NULL
                """
            )
        )
        op.drop_column("nest", "special_clauses")


def _repair_user_agreement_columns() -> None:
    for column_name in ("terms_agreed", "privacy_agreed", "marketing_agreed"):
        _ensure_column(
            "user",
            sa.Column(
                column_name,
                sa.Boolean(),
                server_default=sa.text("false"),
                nullable=False,
            ),
        )
        _ensure_boolean_not_null("user", column_name)


def _repair_issuance_task_columns() -> None:
    _ensure_column(
        "issuance_task",
        sa.Column("visible_to_user_at", sa.DateTime(timezone=True), nullable=True),
    )
    _ensure_column(
        "issuance_task", sa.Column("previous_file_id", sa.UUID(), nullable=True)
    )
    _ensure_column(
        "issuance_task", sa.Column("previous_report_id", sa.UUID(), nullable=True)
    )
    _ensure_column(
        "issuance_task", sa.Column("source_status_id", sa.UUID(), nullable=True)
    )
    _ensure_column(
        "issuance_task",
        sa.Column("source_item_key", sa.String(length=50), nullable=True),
    )
    _ensure_column(
        "issuance_task",
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
    )
    _ensure_column(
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
    _ensure_column(
        "issuance_task",
        sa.Column("change_checked_at", sa.DateTime(timezone=True), nullable=True),
    )

    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE issuance_task
            SET visible_to_user_at = created_at
            WHERE triggered_by IN ('MANUAL', 'MANUAL_UPLOAD')
              AND visible_to_user_at IS NULL
            """
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE issuance_task
            SET issued_at = visible_to_user_at
            WHERE status = 'SUCCESS'
              AND visible_to_user_at IS NOT NULL
              AND issued_at IS NULL
            """
        )
    )

    if not _has_foreign_key("issuance_task", ["previous_file_id"], "file"):
        op.create_foreign_key(
            "fk_issuance_task_previous_file_id_file",
            "issuance_task",
            "file",
            ["previous_file_id"],
            ["id"],
            ondelete="SET NULL",
        )
    if not _has_foreign_key("issuance_task", ["previous_report_id"], "llm_report"):
        op.create_foreign_key(
            "fk_issuance_task_previous_report_id_llm_report",
            "issuance_task",
            "llm_report",
            ["previous_report_id"],
            ["id"],
            ondelete="SET NULL",
        )
    if not _has_foreign_key("issuance_task", ["source_status_id"], "checklist_status"):
        op.create_foreign_key(
            "fk_issuance_task_source_status_id_checklist_status",
            "issuance_task",
            "checklist_status",
            ["source_status_id"],
            ["id"],
            ondelete="SET NULL",
        )

    if not _has_index("issuance_task", "ix_issuance_task_nest_document_active"):
        op.create_index(
            "ix_issuance_task_nest_document_active",
            "issuance_task",
            ["nest_id", "document_type", "status"],
        )
    if not _has_index("issuance_task", "ix_issuance_task_source_status_id"):
        op.create_index(
            "ix_issuance_task_source_status_id",
            "issuance_task",
            ["source_status_id"],
        )


def _repair_contract_clause_checklist() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            DELETE FROM checklist_status
            WHERE item_key IN ('CONTRACT_UPLOAD', 'CONTRACT_CHECK')
            """
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE checklist_status
            SET status = 'TODO',
                updated_at = NOW()
            WHERE item_key = :item_key
            """
        ),
        {"item_key": CONTRACT_ANALYZE},
    )
    bind.execute(
        sa.text(
            """
            INSERT INTO checklist_status (
                id, nest_id, item_key, status, created_at, updated_at
            )
            SELECT gen_random_uuid(), n.id, CAST(:item_key AS varchar),
                   'TODO', NOW(), NOW()
            FROM nest n
            WHERE n.deleted_at IS NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM checklist_status cs
                  WHERE cs.nest_id = n.id
                    AND cs.item_key = CAST(:item_key AS varchar)
              )
            """
        ),
        {"item_key": CONTRACT_ANALYZE},
    )


def _repair_clause_task_index() -> None:
    op.execute(f"DROP INDEX IF EXISTS {LEGACY_CLAUSE_TASK_INDEX_NAME}")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {CLAUSE_TASK_INDEX_NAME} "
        "ON clause_task (nest_id, input_clause, created_at DESC, id DESC)"
    )


def upgrade() -> None:
    """Bring a stamped-but-drifted database back to the current head schema."""
    _repair_nest_clauses()
    _repair_user_agreement_columns()
    _repair_issuance_task_columns()
    _repair_contract_clause_checklist()
    _repair_clause_task_index()


def downgrade() -> None:
    """Repair migrations are intentionally not destructive on downgrade."""
    pass
