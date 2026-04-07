"""remove_others_property_type

Revision ID: f91c0a6b8d2e
Revises: d4b7c6e5f8a1
Create Date: 2026-04-02 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f91c0a6b8d2e"
down_revision: Union[str, Sequence[str], None] = "d4b7c6e5f8a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LEGACY_PROPERTY_TYPE = "OTHERS"


def _count_rows(bind, query: str) -> int:
    return int(
        bind.execute(sa.text(query), {"legacy_code": LEGACY_PROPERTY_TYPE}).scalar_one()
    )


def _assert_no_legacy_others_usage() -> None:
    bind = op.get_bind()

    nest_count = _count_rows(
        bind,
        """
        SELECT COUNT(*)
        FROM nest AS n
        JOIN property_type AS pt ON pt.id = n.type_id
        WHERE pt.code = :legacy_code
        """,
    )
    trade_price_count = _count_rows(
        bind,
        """
        SELECT COUNT(*)
        FROM trade_price
        WHERE housing_type = :legacy_code
        """,
    )
    underwater_report_count = _count_rows(
        bind,
        """
        SELECT COUNT(*)
        FROM underwater_risk_report
        WHERE housing_type = :legacy_code
        """,
    )

    if any((nest_count, trade_price_count, underwater_report_count)):
        raise RuntimeError(
            "OTHERS 주택유형 데이터가 남아 있어 마이그레이션을 진행할 수 없습니다. "
            f"nest={nest_count}, trade_price={trade_price_count}, "
            f"underwater_risk_report={underwater_report_count}. "
            "관련 데이터를 먼저 정리한 뒤 다시 실행해 주세요."
        )


def upgrade() -> None:
    """Upgrade schema."""

    _assert_no_legacy_others_usage()

    op.execute(
        sa.text(
            """
            DELETE FROM property_type
            WHERE code = :legacy_code
            """
        ).bindparams(legacy_code=LEGACY_PROPERTY_TYPE)
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.execute(
        """
        INSERT INTO property_type (code, name)
        SELECT 'OTHERS', U&'\\AE30\\D0C0'
        WHERE NOT EXISTS (
            SELECT 1
            FROM property_type
            WHERE code = 'OTHERS'
        )
        """
    )
