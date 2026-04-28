"""index_clause_task_nest_input

TD-317 통합 전 브리지 리비전. 이미 이 리비전을 적용한 로컬/개발 환경에서
체인이 깨지지 않도록 유지하며, 여기서 만든 인덱스는 `e1f2a3b4c5d6`에서
DROP 후 tie-breaker 포함 인덱스로 재생성된다. 통합으로 다시 합치지 말 것.

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
Create Date: 2026-04-28 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op


revision: str = "d0e1f2a3b4c5"
down_revision: Union[str, Sequence[str], None] = "c9d0e1f2a3b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


INDEX_NAME = "ix_clause_task_nest_input_created"


def upgrade() -> None:
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {INDEX_NAME} "
        "ON clause_task (nest_id, input_clause, created_at DESC)"
    )


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
