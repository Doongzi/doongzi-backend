"""separate_insurance_analysis_report

Revision ID: f4c9a8d2e1b6
Revises: e8a3f1d57c20
Create Date: 2026-05-29 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "f4c9a8d2e1b6"
down_revision: Union[str, Sequence[str], None] = "e8a3f1d57c20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "insurance_analysis_report",
        sa.Column(
            "id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("nest_id", sa.UUID(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "ELIGIBLE",
                "INELIGIBLE",
                "PENDING",
                name="insurancestatusenum",
                native_enum=False,
                length=20,
            ),
            nullable=False,
            comment="ELIGIBLE, INELIGIBLE, PENDING",
        ),
        sa.Column(
            "eligible",
            sa.Boolean(),
            nullable=True,
            comment="보증보험 가능 여부. PENDING이면 NULL",
        ),
        sa.Column(
            "ineligible_reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
            comment='미충족 사유: {"reasons": [{"code": "...", "message": "..."}]}',
        ),
        sa.Column(
            "warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
            comment="판정 보류/주의 안내 문구",
        ),
        sa.Column(
            "analysis",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
            comment="InsuranceAnalysisDetail 스냅샷",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["nest_id"], ["nest.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_insurance_report_nest",
        "insurance_analysis_report",
        ["nest_id"],
        unique=False,
    )
    op.create_index(
        "idx_insurance_report_status",
        "insurance_analysis_report",
        ["status"],
        unique=False,
    )
    op.execute(
        """
        CREATE INDEX idx_insurance_report_nest_created
        ON insurance_analysis_report (nest_id, created_at DESC, id DESC)
        """
    )
    op.drop_column("underwater_risk_report", "insurance_eligible")
    op.drop_column("underwater_risk_report", "insurance_ineligible_reasons")


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column(
        "underwater_risk_report",
        sa.Column(
            "insurance_ineligible_reasons",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            comment='미충족 사유: {"reasons": [{"code": "...", "message": "..."}]}',
        ),
    )
    op.add_column(
        "underwater_risk_report",
        sa.Column(
            "insurance_eligible",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=True,
            comment="보증보험 가입 요건 충족 여부 (NULL=미확인, True=가능, False=불가)",
        ),
    )
    op.execute("DROP INDEX IF EXISTS idx_insurance_report_nest_created")
    op.drop_index(
        "idx_insurance_report_status", table_name="insurance_analysis_report"
    )
    op.drop_index("idx_insurance_report_nest", table_name="insurance_analysis_report")
    op.drop_table("insurance_analysis_report")
