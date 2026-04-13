"""backfill_new_checklist_item_keys

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-04-07 00:00:00.000000

"""

from typing import Sequence, Union
import uuid

import sqlalchemy as sa
from alembic import op

revision: str = "e6f7a8b9c0d1"
down_revision: Union[str, Sequence[str], None] = "d5e6f7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# 신규 item_key → 선행 item_key (없으면 None, 초기 상태 TODO)
NEW_ITEM_KEYS: dict[str, str | None] = {
    "REGISTRY_REANALYZE": "REGISTRY_REISSUE",
    "CONTRACT_ANALYZE": "CONTRACT_UPLOAD",
    "REGISTRY_FINAL_ISSUE": None,
    "REGISTRY_FINAL_ANALYZE": "REGISTRY_FINAL_ISSUE",
}


def upgrade() -> None:
    bind = op.get_bind()

    # 모든 둥지 ID 조회
    nest_ids = [
        row[0]
        for row in bind.execute(
            sa.text("SELECT id FROM nest WHERE deleted_at IS NULL")
        ).fetchall()
    ]

    for nest_id in nest_ids:
        # 해당 둥지의 기존 item_key → status 맵
        existing_rows = bind.execute(
            sa.text(
                "SELECT item_key, status FROM checklist_status WHERE nest_id = :nest_id"
            ),
            {"nest_id": nest_id},
        ).fetchall()
        existing: dict[str, str] = {row[0]: row[1] for row in existing_rows}

        for item_key, prerequisite in NEW_ITEM_KEYS.items():
            if item_key in existing:
                continue

            # 선행 항목이 없으면 TODO, 있으면 선행 항목의 완료 여부에 따라 결정
            if prerequisite is None:
                initial_status = "TODO"
            elif existing.get(prerequisite) == "SUCCESS":
                initial_status = "TODO"
            else:
                initial_status = "LOCKED"

            bind.execute(
                sa.text(
                    """
                    INSERT INTO checklist_status (id, nest_id, item_key, status, created_at, updated_at)
                    VALUES (:id, :nest_id, :item_key, :status, NOW(), NOW())
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "nest_id": nest_id,
                    "item_key": item_key,
                    "status": initial_status,
                },
            )


def downgrade() -> None:
    bind = op.get_bind()

    for item_key in NEW_ITEM_KEYS:
        bind.execute(
            sa.text("DELETE FROM checklist_status WHERE item_key = :item_key"),
            {"item_key": item_key},
        )
