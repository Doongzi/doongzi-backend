"""setup_nest_clause_analysis

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
Create Date: 2026-04-28 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = "e1f2a3b4c5d6"
down_revision: Union[str, Sequence[str], None] = "d0e1f2a3b4c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


REMOVED_ITEM_KEYS = ("CONTRACT_UPLOAD", "CONTRACT_CHECK")
CONTRACT_ANALYZE = "CONTRACT_ANALYZE"
INDEX_NAME = "ix_clause_task_nest_text_created"
LEGACY_INDEX_NAME = "ix_clause_task_nest_input_created"


def _has_column(table_name: str, column_name: str) -> bool:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return any(
        column["name"] == column_name for column in inspector.get_columns(table_name)
    )


def upgrade() -> None:
    """Persist nest clauses and collapse legacy contract checklist rows."""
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

    op.execute(f"DROP INDEX IF EXISTS {LEGACY_INDEX_NAME}")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {INDEX_NAME} "
        "ON clause_task (nest_id, input_clause, created_at DESC, id DESC)"
    )


def downgrade() -> None:
    """Restore legacy contract checklist placeholders and remove nest clauses."""
    bind = op.get_bind()

    op.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {LEGACY_INDEX_NAME} "
        "ON clause_task (nest_id, input_clause, created_at DESC)"
    )

    for item_key in REMOVED_ITEM_KEYS:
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
            {"item_key": item_key},
        )

    bind.execute(
        sa.text(
            """
            UPDATE checklist_status
            SET status = 'LOCKED',
                updated_at = NOW()
            WHERE item_key = :item_key
            """
        ),
        {"item_key": CONTRACT_ANALYZE},
    )

    if _has_column("nest", "clauses") and not _has_column("nest", "special_clauses"):
        op.alter_column("nest", "clauses", new_column_name="special_clauses")
    elif _has_column("nest", "clauses"):
        op.drop_column("nest", "clauses")
