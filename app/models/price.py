"""매매가격(시세) 및 깡통전세 위험도 ORM 모델.

ERD 변경 이력:
  - 기존 4개 한글 매매가격 테이블(아파트/오피스텔/연립다세대/단독다가구) → TRADE_PRICE 통합
  - INSURANCE_UNDERWATER_REPORT (placeholder) → UNDERWATER_RISK_REPORT 재설계
"""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
import uuid

from .base import Base, TimestampMixin
from .enums import RiskLevelEnum


# ────────────────────────────────────────────
# 매매가격(시세) 통합 테이블
# ────────────────────────────────────────────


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

    # PK
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # 매물 연결 (선택적 — 시세 조회 시점에 NEST가 아직 없을 수 있음)
    nest_id = Column(
        UUID(as_uuid=True),
        ForeignKey("nest.id", ondelete="SET NULL"),
        nullable=True,
    )

    # 주택 분류 — HousingType enum값 (apartment, officetel, rowhouse, ...)
    housing_type = Column(String(20), nullable=False)

    # ── 주소 정보 (정규화) ──
    sido = Column(String(20), nullable=False, comment="시도")
    sigungu = Column(String(20), nullable=False, comment="시군구")
    bjdong = Column(String(30), nullable=False, comment="법정동")
    bonbun = Column(String(10), nullable=False, comment="본번")
    bubun = Column(String(10), nullable=False, server_default="0", comment="부번")
    road_address = Column(String(255), nullable=True, comment="도로명 주소 전체")
    jibun_address = Column(String(255), nullable=True, comment="지번 주소 전체")
    pnu_code = Column(String(19), nullable=True, comment="PNU 코드 (19자리)")
    building_name = Column(String(100), nullable=True, comment="건물명")

    # ── 물건 상세 ──
    exclusive_area = Column(Float, nullable=True, comment="전용면적 (㎡)")
    land_share = Column(Float, nullable=True, comment="대지지분 (㎡) — 연립다세대용")
    total_floor_area = Column(Float, nullable=True, comment="건물 전체 연면적 (㎡) — 단독다가구용")
    land_area = Column(Float, nullable=True, comment="대지면적 (㎡) — 단독다가구용")
    floor = Column(Integer, nullable=True, comment="층 — 아파트, 오피스텔")
    dong = Column(String(20), nullable=True, comment="동 — 아파트")
    ho = Column(String(20), nullable=True, comment="호")

    # ── 거래 정보 ──
    trade_price = Column(BigInteger, nullable=False, comment="매매가 (원 단위)")
    trade_date = Column(Date, nullable=False, comment="매매일")
    trade_year = Column(Integer, nullable=False, comment="매매년도 (필터 편의)")
    trade_month = Column(Integer, nullable=False, comment="매매월")

    # ── 부가 정보 ──
    building_age = Column(Integer, nullable=True, comment="노후도 (연)")
    data_source = Column(
        String(20), nullable=False, server_default="api",
        comment="데이터 출처: api, manual, migration",
    )

    __table_args__ = (
        # 동일 물건 동일 날짜 중복 삽입 방지
        UniqueConstraint(
            "housing_type", "pnu_code", "building_name",
            "dong", "ho", "exclusive_area", "trade_date",
            name="uq_trade_price_unique",
        ),
        # 주소 기반 조회 인덱스
        Index("idx_trade_price_pnu", "pnu_code"),
        Index("idx_trade_price_address", "sido", "sigungu", "bjdong", "bonbun", "bubun"),
        Index("idx_trade_price_date", trade_date.desc()),
        Index("idx_trade_price_nest", "nest_id", postgresql_where=nest_id.isnot(None)),
        Index("idx_trade_price_type_date", "housing_type", trade_date.desc()),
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
    깡통전세 위험 등급 및 보증보험 가입 요건 충족 여부를 판정한다.

    gap_ratio = (estimated_price - deposit) / estimated_price × 100

    risk_level 판정 기준:
    - SAFE:     gap_ratio ≥ 30%  (시세의 70% 이하 보증금)
    - CAUTION:  20% ≤ gap_ratio < 30%
    - DANGER:   0% < gap_ratio < 20%
    - CRITICAL: gap_ratio ≤ 0%  (보증금 ≥ 시세, 깡통전세)
    """

    __tablename__ = "underwater_risk_report"

    # PK
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # 매물 연결 (필수 — 리포트는 반드시 매물에 귀속)
    nest_id = Column(
        UUID(as_uuid=True),
        ForeignKey("nest.id", ondelete="CASCADE"),
        nullable=False,
    )

    # ── 입력 스냅샷 ──
    housing_type = Column(String(20), nullable=False)
    address_road = Column(String(255), nullable=False)
    deposit = Column(BigInteger, nullable=False, comment="보증금 (원)")
    rent = Column(BigInteger, nullable=True, server_default="0", comment="월세 (원)")

    # ── 시세 산출 결과 참조 ──
    estimated_price = Column(BigInteger, nullable=False, comment="산출 시세 (원)")
    price_source = Column(String(20), nullable=False, comment="시세 소스 (kb, rtech, ...)")
    price_rank_used = Column(Integer, nullable=False, comment="사용된 Rank (1~6)")

    # ── 깡통전세 판정 ──
    gap_amount = Column(BigInteger, nullable=False, comment="시세 - 보증금 (원)")
    gap_ratio = Column(Float, nullable=False, comment="(시세 - 보증금) / 시세 × 100")
    risk_level = Column(
        String(10), nullable=False,
        comment="SAFE, CAUTION, DANGER, CRITICAL",
    )
    risk_description = Column(Text, nullable=True, comment="판정 근거 설명")

    # ── 보증보험 가입 요건 판정 ──
    insurance_eligible = Column(
        Boolean, nullable=False, server_default="false",
        comment="보증보험 가입 요건 충족 여부",
    )
    insurance_ineligible_reasons = Column(
        JSONB, nullable=True,
        comment='미충족 사유: [{"code": "...", "message": "..."}]',
    )

    __table_args__ = (
        Index("idx_urr_nest", "nest_id"),
        Index("idx_urr_risk_level", "risk_level"),
    )

    def __repr__(self) -> str:
        return (
            f"<UnderwaterRiskReport nest={self.nest_id} "
            f"risk={self.risk_level} gap={self.gap_ratio:.1f}%>"
        )
