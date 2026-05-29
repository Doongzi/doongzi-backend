"""매매가격(시세) 및 깡통전세 위험도 ORM 모델."""

from __future__ import annotations

import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    BigInteger,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import TimestampMixin, Base
from .enums import InsuranceStatusEnum, PropertyTypeEnum, RiskLevelEnum

if TYPE_CHECKING:
    from .nest import Nest


class TradePrice(Base, TimestampMixin):
    """매매가격(시세) 통합 테이블.

    기존 아파트/오피스텔/연립다세대/단독다가구 4개 테이블을 하나로 통합한다.
    housing_type 컬럼으로 주택 유형을 구분한다.

    주요 사용처:
    - repository.py: DB Look-aside (1년 이내 매매가 사전 조회)
    - service.py: Waterfall Rank 4 (실거래가) 결과 저장
    - real_transaction_client.py: 공공데이터포털 실거래가 API 결과 적재
    """

    __tablename__ = "trade_price"

    # PK — PostgreSQL UUID 타입 명시 (포터빌리티보다 PostgreSQL 최적화 우선)
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )

    # 매물 연결 (선택적 — 시세 조회 시점에 NEST가 아직 없을 수 있음)
    nest_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("nest.id", ondelete="SET NULL")
    )

    # 주택 분류 — PropertyTypeEnum 값으로 구분
    housing_type: Mapped[PropertyTypeEnum] = mapped_column(
        Enum(PropertyTypeEnum, native_enum=False, length=20)
    )

    # ── 주소 정보 (정규화) ──
    sido: Mapped[str] = mapped_column(String(20), comment="시도")
    sigungu: Mapped[str] = mapped_column(String(20), comment="시군구")
    bjdong: Mapped[str] = mapped_column(String(30), comment="법정동")
    bonbun: Mapped[str] = mapped_column(String(10), comment="본번")
    bubun: Mapped[str] = mapped_column(
        String(10), default="0", server_default="0", comment="부번"
    )
    road_address: Mapped[str | None] = mapped_column(
        String(255), comment="도로명 주소 전체"
    )
    jibun_address: Mapped[str | None] = mapped_column(
        String(255), comment="지번 주소 전체"
    )
    pnu_code: Mapped[str | None] = mapped_column(
        String(19), comment="PNU 코드 (19자리)"
    )
    building_name: Mapped[str | None] = mapped_column(String(100), comment="건물명")

    # ── 물건 상세 ──
    exclusive_area: Mapped[float | None] = mapped_column(comment="전용면적 (㎡)")
    land_share: Mapped[float | None] = mapped_column(
        comment="대지지분 (㎡) — 연립다세대용"
    )
    total_floor_area: Mapped[float | None] = mapped_column(
        comment="건물 전체 연면적 (㎡) — 단독다가구용"
    )
    land_area: Mapped[float | None] = mapped_column(
        comment="대지면적 (㎡) — 단독다가구용"
    )
    floor: Mapped[int | None] = mapped_column(comment="층 — 아파트, 오피스텔")
    dong: Mapped[str | None] = mapped_column(String(20), comment="동 — 아파트")
    ho: Mapped[str | None] = mapped_column(String(20), comment="호")

    # ── 거래 정보 ──
    trade_price: Mapped[int] = mapped_column(BigInteger, comment="매매가 (원 단위)")
    trade_date: Mapped[date | None] = mapped_column(
        comment="매매일/기준일 (실거래가만 실제 거래일, 나머지 소스는 기준일 또는 NULL)"
    )
    trade_year: Mapped[int] = mapped_column(comment="매매년도 (필터 편의)")
    trade_month: Mapped[int] = mapped_column(comment="매매월")

    # ── 부가 정보 ──
    building_age: Mapped[int | None] = mapped_column(comment="노후도 (연)")
    data_source: Mapped[str] = mapped_column(
        String(20),
        default="api",
        server_default="api",
        comment="데이터 출처: api, manual, migration",
    )

    # ── Relationship (단방향) ──
    nest: Mapped["Nest | None"] = relationship()

    __table_args__ = (
        # 동일 물건 동일 날짜 중복 삽입 방지
        UniqueConstraint(
            "housing_type",
            "pnu_code",
            "building_name",
            "dong",
            "ho",
            "exclusive_area",
            "trade_date",
            name="uq_trade_price_unique",
        ),
        # 주소 기반 조회 인덱스
        Index("idx_trade_price_pnu", "pnu_code"),
        Index(
            "idx_trade_price_address", "sido", "sigungu", "bjdong", "bonbun", "bubun"
        ),
        Index("idx_trade_price_date", "trade_date"),
        Index(
            "idx_trade_price_nest",
            "nest_id",
            postgresql_where=text("nest_id IS NOT NULL"),
        ),
        Index("idx_trade_price_type_date", "housing_type", "trade_date"),
    )

    def __repr__(self) -> str:
        return (
            f"<TradePrice {self.housing_type} {self.building_name or ''} "
            f"{self.dong or ''}-{self.ho or ''} "
            f"{self.trade_price:,}원 ({self.trade_date})>"
        )


# ────────────────────────────────────────────
# 깡통전세 위험도 리포트
# ────────────────────────────────────────────


class UnderwaterRiskReport(Base, TimestampMixin):
    """깡통전세 위험도 리포트.

    시세 산정 결과를 바탕으로 보증금 대비 시세 갭(gap)을 계산하고,
    깡통전세 위험 등급을 판정한다.

    gap_ratio = (estimated_price - deposit) / estimated_price × 100

    risk_level 판정 기준:
    - SAFE:     gap_ratio >= 30%  (시세의 70% 이하 보증금)
    - CAUTION:  20% <= gap_ratio < 30%
    - DANGER:   0% < gap_ratio < 20%
    - CRITICAL: gap_ratio <= 0%  (보증금 >= 시세, 깡통전세)
    """

    __tablename__ = "underwater_risk_report"

    # PK
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )

    # 매물 연결 (필수 — 리포트는 반드시 매물에 귀속)
    nest_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nest.id", ondelete="CASCADE")
    )

    # ── 입력 스냅샷 ──
    housing_type: Mapped[PropertyTypeEnum] = mapped_column(
        Enum(PropertyTypeEnum, native_enum=False, length=20)
    )
    address_road: Mapped[str] = mapped_column(String(255))
    deposit: Mapped[int] = mapped_column(BigInteger, comment="보증금 (원)")
    rent: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0", comment="월세 (원)"
    )

    # ── 시세 산출 결과 참조 ──
    estimated_price: Mapped[int] = mapped_column(BigInteger, comment="산출 시세 (원)")
    price_source: Mapped[str] = mapped_column(
        String(20), comment="시세 소스 (kb, rtech, ...)"
    )
    price_rank_used: Mapped[int] = mapped_column(comment="사용된 Rank (1~6)")

    # ── 깡통전세 판정 ──
    gap_amount: Mapped[int] = mapped_column(BigInteger, comment="시세 - 보증금 (원)")
    gap_ratio: Mapped[float] = mapped_column(comment="(시세 - 보증금) / 시세 × 100")
    risk_level: Mapped[RiskLevelEnum] = mapped_column(
        Enum(RiskLevelEnum, native_enum=False),
        comment="SAFE, CAUTION, DANGER, CRITICAL",
    )
    risk_description: Mapped[str | None] = mapped_column(Text, comment="판정 근거 설명")
    warnings: Mapped[list[str]] = mapped_column(
        JSONB,
        default=list,
        server_default=text("'[]'::jsonb"),
        comment="분석 시 주의 안내 문구",
    )

    # ── Relationship (단방향) ──
    nest: Mapped["Nest"] = relationship()

    __table_args__ = (
        Index("idx_urr_nest", "nest_id"),
        Index("idx_urr_risk_level", "risk_level"),
    )

    def __repr__(self) -> str:
        return (
            f"<UnderwaterRiskReport nest={self.nest_id} "
            f"risk={self.risk_level} gap={self.gap_ratio:.1f}%>"
        )


# ────────────────────────────────────────────
# 보증보험 판정 리포트
# ────────────────────────────────────────────


class InsuranceAnalysisReport(Base, TimestampMixin):
    """보증보험 판정 리포트."""

    __tablename__ = "insurance_analysis_report"

    # 정렬용 DESC 복합 인덱스는 Alembic migration에서 직접 생성한다.
    __table_args__ = (
        Index("idx_insurance_report_nest", "nest_id"),
        Index("idx_insurance_report_status", "status"),
    )

    # PK
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )

    # 매물 연결 (필수 — 리포트는 반드시 매물에 귀속)
    nest_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("nest.id", ondelete="CASCADE")
    )

    # ── 보증보험 판정 결과 ──
    status: Mapped[InsuranceStatusEnum] = mapped_column(
        Enum(InsuranceStatusEnum, native_enum=False, length=20),
        comment="ELIGIBLE, INELIGIBLE, PENDING",
    )
    eligible: Mapped[bool | None] = mapped_column(
        comment="보증보험 가능 여부. PENDING이면 NULL"
    )
    ineligible_reasons: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
        comment='미충족 사유: {"reasons": [{"code": "...", "message": "..."}]}',
    )
    warnings: Mapped[list[str]] = mapped_column(
        JSONB,
        default=list,
        server_default=text("'[]'::jsonb"),
        comment="판정 보류/주의 안내 문구",
    )
    analysis: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
        comment="InsuranceAnalysisDetail 스냅샷",
    )

    # ── Relationship (단방향) ──
    nest: Mapped["Nest"] = relationship()

    def __repr__(self) -> str:
        return f"<InsuranceAnalysisReport nest={self.nest_id} status={self.status}>"
