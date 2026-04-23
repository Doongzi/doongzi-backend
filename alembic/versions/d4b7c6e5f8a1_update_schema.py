"""update_schema

Revision ID: d4b7c6e5f8a1
Revises: c2c351f77624
Create Date: 2026-04-02 15:15:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d4b7c6e5f8a1"
down_revision: Union[str, Sequence[str], None] = "c2c351f77624"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONTRACT_TYPE_CHECK_NAME = "ck_nest_contract_type_allowed"
ACTIVE_CONTRACT_TYPES = ("JEONSE", "WOLSE")
LEGACY_CONTRACT_TYPES = ("JEONSE", "WOLSE", "BANJEONSE")


def _drop_contract_type_check_constraints() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    for check in inspector.get_check_constraints("nest"):
        sqltext = (check.get("sqltext") or "").lower()
        name = check.get("name")
        if name and "contract_type" in sqltext:
            op.drop_constraint(name, "nest", type_="check")


def _create_contract_type_check(allowed_values: tuple[str, ...]) -> None:
    allowed_values_sql = ", ".join(f"'{value}'" for value in allowed_values)
    op.create_check_constraint(
        CONTRACT_TYPE_CHECK_NAME,
        "nest",
        f"contract_type IN ({allowed_values_sql})",
    )


def upgrade() -> None:
    """Upgrade schema."""
    _drop_contract_type_check_constraints()
    _create_contract_type_check(ACTIVE_CONTRACT_TYPES)


def downgrade() -> None:
    """Downgrade schema."""
    _drop_contract_type_check_constraints()
    _create_contract_type_check(LEGACY_CONTRACT_TYPES)
