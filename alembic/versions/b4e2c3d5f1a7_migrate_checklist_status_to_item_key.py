"""migrate_checklist_status_to_item_key

Revision ID: b4e2c3d5f1a7
Revises: a3f1b2c4d5e6
Create Date: 2026-04-07 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b4e2c3d5f1a7"
down_revision: Union[str, Sequence[str], None] = "a3f1b2c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# 기존 ChecklistItem.title → 신규 item_key 매핑
# 구조 변경으로 통합된 항목은 대표 키로 수렴시킨다.
_TITLE_TO_KEY = {
    "다가구 주택 보증보험 확인하기": "INSURANCE_CHECK_DAGAGU",
    "아파트·오피스텔·연립다세대·단독주택 보증보험 확인하기": "INSURANCE_CHECK_OTHERS",
    "등기부등본 발급하기": "REGISTRY_ISSUE",
    "등기부등본 분석하기": "REGISTRY_ANALYZE",
    # 구 하위 항목 → TRUST_LANDLORD 그룹의 자식 REGISTRY_ANALYZE로 수렴
    "신탁 등기 확인하기": "REGISTRY_ANALYZE",
    "집주인 소유권 확인하기": "REGISTRY_ANALYZE",
    "다가구 주택 깡통전세 분석": "EMPTY_JEONSE_DAGAGU",
    "연립다세대·단독주택 깡통전세 분석하기": "EMPTY_JEONSE_YEONLIP",
    "아파트·오피스텔 깡통전세 분석": "EMPTY_JEONSE_APT_OFFICE",
    "불법·위반 건축물 여부 확인하기": "ILLEGAL_BUILDING",
    "건축물대장 발급하기": "BUILDING_ISSUE",
    "건축물대장 분석하기": "BUILDING_ANALYZE",
    "등기부등본 한 번 더 확인하기 (계약 직전)": "REGISTRY_RECHECK",
    "중개 수수료 확인하기": "BROKERAGE_FEE",
    "공인중개사 자격 확인하기": "BROKER_VERIFY",
    "집주인 신분증 확인하기": "LANDLORD_VERIFY",
    "대리인과 계약할 때: 위임장 확인하기": "PROXY_AUTHORIZATION",
    "대리인과 계약할 때: 인감증명서 진위 및 송금 원칙 확인": "PROXY_SEAL_VERIFY",
    "집주인의 미납 세금·임금채권 확인하기": "UNPAID_TAX",
    "선순위 세입자 확인하기 (주민센터 방문)": "RESIDENT_CHECK",
    # 구 CONTRACT_DRAFT → CONTRACT_UPLOAD, CONTRACT_TOXIC → CONTRACT_CHECK
    "계약서 초안 미리 받아 검토하기": "CONTRACT_UPLOAD",
    "계약서 독소조항 확인 및 필수 방어 특약 넣기": "CONTRACT_CHECK",
    "관리비 세부 내역 산정 근거 요구하기": "MANAGEMENT_FEE_CHECK",
    "잔금 치르기 전 최종 점검하기": "BALANCE_CHECK",
    "전입신고하여 대항력 확보하기": "MOVE_IN",
    "이사하기 전 집 상태 사진 찍어두기": "PHOTO",
    # 구 하위 항목(ELIGIBLE, SUBMIT) → LEASE_REPORT 단일 키로 수렴
    "임대차 계약 신고하기": "LEASE_REPORT",
    "임대차신고제 대상인지 확인하기": "LEASE_REPORT",
    "임대차신고제 신고하기": "LEASE_REPORT",
    "확정일자 받기": "FIXED_DATE",
    "전세보증금 반환보증 가입하기": "DEPOSIT_INSURANCE",
}


def upgrade() -> None:
    """Upgrade schema.

    1. checklist_status.item_id를 nullable로 전환
       (팩토리 파이프라인 기반 신규 행은 item_id 없이 생성됨)
    2. 기존 rows에 item_key 및 status 백필
    3. 동일 nest 내 중복 item_key 제거 (수렴 매핑으로 발생 가능)
    4. item_key NOT NULL 제약 추가
    """
    bind = op.get_bind()

    # 1. item_id nullable 전환
    op.alter_column(
        "checklist_status", "item_id", existing_type=sa.Integer(), nullable=True
    )

    # 2. item_key 백필 (checklist_item.title 기준)
    for title, item_key in _TITLE_TO_KEY.items():
        bind.execute(
            sa.text(
                """
                UPDATE checklist_status cs
                SET    item_key = :item_key,
                       status   = 'TODO'
                FROM   checklist_item ci
                WHERE  cs.item_id  = ci.id
                  AND  ci.title    = :title
                  AND  cs.item_key IS NULL
                """
            ),
            {"title": title, "item_key": item_key},
        )

    # 3. 동일 nest 내 중복 item_key 제거 (id가 작은 row 하나만 유지)
    bind.execute(
        sa.text(
            """
            DELETE FROM checklist_status
            WHERE id IN (
                SELECT id
                FROM (
                    SELECT id,
                           ROW_NUMBER() OVER (
                               PARTITION BY nest_id, item_key
                               ORDER BY id
                           ) AS rn
                    FROM checklist_status
                    WHERE item_key IS NOT NULL
                ) ranked
                WHERE rn > 1
            )
            """
        )
    )

    # 4. 매핑되지 않은 잔여 rows 제거 (구조 변경으로 폐기된 항목)
    bind.execute(sa.text("DELETE FROM checklist_status WHERE item_key IS NULL"))

    # 5. item_key NOT NULL 제약 추가
    op.alter_column(
        "checklist_status", "item_key", existing_type=sa.String(50), nullable=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column(
        "checklist_status", "item_key", existing_type=sa.String(50), nullable=True
    )
    op.alter_column(
        "checklist_status", "item_id", existing_type=sa.Integer(), nullable=False
    )
