"""collapse_contract_clause_checklist

TD-317 통합 전 브리지 리비전. 이미 이 리비전을 적용한 로컬/개발 환경에서
체인이 깨지지 않도록 유지하며, 실제 동작은 `e1f2a3b4c5d6`에서 idempotent하게
다시 적용된다. 통합으로 다시 합치지 말 것.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-04-28 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c9d0e1f2a3b4"
down_revision: Union[str, Sequence[str], None] = "b8c9d0e1f2a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


REMOVED_ITEM_KEYS = ("CONTRACT_UPLOAD", "CONTRACT_CHECK")
CONTRACT_ANALYZE = "CONTRACT_ANALYZE"


def upgrade() -> None:
    """Collapse the legacy contract checklist rows into CONTRACT_ANALYZE."""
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


def downgrade() -> None:
    """Restore legacy placeholders for environments rolling back to this shape."""
    bind = op.get_bind()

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
