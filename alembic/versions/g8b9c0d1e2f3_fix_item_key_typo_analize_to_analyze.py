"""fix_item_key_typo_analize_to_analyze

Revision ID: g8b9c0d1e2f3
Revises: f7a8b9c0d1e2
Create Date: 2026-04-07 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "g8b9c0d1e2f3"
down_revision: Union[str, Sequence[str], None] = "f7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# 오타 수정: ANALIZE → ANALYZE
_RENAMES: list[tuple[str, str]] = [
    ("REGISTRY_REANALIZE", "REGISTRY_REANALYZE"),
    ("REGISTRY_FINAL_ANALIZE", "REGISTRY_FINAL_ANALYZE"),
]


def upgrade() -> None:
    """
    Input:
        없음

    Output:
        없음

    Exception:
        없음

    Description:
        checklist_status 테이블의 item_key 값 중 오타가 있는 키를 올바른 값으로 수정합니다.
        REGISTRY_REANALIZE → REGISTRY_REANALYZE
        REGISTRY_FINAL_ANALIZE → REGISTRY_FINAL_ANALYZE
    """
    bind = op.get_bind()
    for old_key, new_key in _RENAMES:
        bind.execute(
            sa.text(
                "UPDATE checklist_status SET item_key = :new_key WHERE item_key = :old_key"
            ),
            {"old_key": old_key, "new_key": new_key},
        )


def downgrade() -> None:
    """
    Input:
        없음

    Output:
        없음

    Exception:
        없음

    Description:
        upgrade의 역연산: 수정된 item_key를 원래 오타 값으로 되돌립니다.
    """
    bind = op.get_bind()
    for old_key, new_key in _RENAMES:
        bind.execute(
            sa.text(
                "UPDATE checklist_status SET item_key = :old_key WHERE item_key = :new_key"
            ),
            {"old_key": old_key, "new_key": new_key},
        )
