"""Price 모듈 내부 스키마 정의.

시세 조회 과정에서 계층 간 데이터를 전달하는 데이터 클래스를 정의한다.
HTTP 응답 직렬화용 BaseResponse와 무관하며, 내부 데이터 흐름 전용이다.

의존: enums.py (HousingType, PriceSource), address.py (ResolvedAddress)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from app.domains.price.address import ResolvedAddress
from app.domains.price.enums import HousingType


@dataclass
class EnrichedPriceQuery:
    """시세 조회 쿼리.

    JusoClient가 주소를 정규화한 이후, Service가 clients에 전달하는 객체이다.
    "어떤 주소의 어떤 주택유형, 몇 ㎡" 정보를 캡슐화한다.

    Attributes:
        address: Juso API로 정규화된 주소 정보
        housing_type: HUG 가이드라인 기준 주택유형
        exclusive_area: 전용면적 (㎡)
        dong: 아파트 동 번호 — 없으면 None (예: "101동")
        ho: 호 번호 — 없으면 None (예: "1502호")
        floor: 층수 — 최저층 판단에 사용 (예: 1, 2, 15). None이면 산술평균 적용.
        completion_date: 준공일 — 분양가 적용 조건 판단 (1년 미경과 여부)
        deposit: 보증금 (원) — Fallback 시 기준 금액 계산에 사용
    """

    address: ResolvedAddress
    housing_type: HousingType
    exclusive_area: float
    dong: str | None = field(default=None)
    ho: str | None = field(default=None)
    floor: int | None = field(default=None)
    completion_date: datetime | None = field(default=None)
    deposit: int | None = field(default=None)

    def is_lowest_floor(self) -> bool:
        """최저층(1층 또는 2층) 여부를 반환한다.

        HUG 가이드라인: 아파트 최저층 및 오피스텔은 하한가 적용.
        """
        if self.floor is None:
            return False
        return self.floor <= 2

    def is_within_one_year_of_completion(self) -> bool:
        """준공 후 1년 미경과 여부를 반환한다.

        분양가격 90% 적용 조건: 준공 후 1년이 지나지 않은 주택에 한함.
        """
        if self.completion_date is None:
            return False
        one_year_ago = datetime.now(timezone.utc) - timedelta(days=365)
        return self.completion_date > one_year_ago


@dataclass
class PriceResult:
    """시세 조회 결과.

    각 client의 _do_fetch()가 반환하는 객체이다.
    Service 레이어에서 소스별 결과를 비교하거나 우선순위를 적용한다.

    Attributes:
        source: 데이터 소스 식별자 (PriceSource.value 문자열, 예: "rtech")
        price: 시세 금액 (원)
        price_type: 시세 유형 설명 (예: "부동산원시세", "안심전세참고시세_하한가")
        raw_data: 원본 API 응답 데이터 (감사 추적 및 디버깅용)
        retrieved_at: 조회 시각 (UTC)
    """

    source: str
    price: int
    price_type: str
    raw_data: dict
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class PriceServiceResult:
    """시세 조회 서비스 최종 결과.

    Service 레이어가 Waterfall 로직을 거쳐 반환하는 객체이다.
    깡통전세 판정(can_service)이나 보증보험 가입 판정(insurance_service)에서 사용한다.

    Attributes:
        source: 데이터 소스 식별자 (예: "rtech", "safe_jeonse")
        price: 최종 시세 금액 (원). Fallback 시 0원일 수 있음.
        price_type: 시세 유형 설명
        rank: 사용된 Waterfall Rank (1~6)
        raw_data: 원본 API 응답 데이터. Fallback 시 토지공시지가 정보 포함:
            - land_price_per_sqm: 개별공시지가 (원/㎡)
            - land_price_source: 데이터 소스 ("realtyprice")
            - land_price_type: 가격 유형 ("개별공시지가")
        cached: DB 캐시에서 조회되었는지 여부
        requires_manual_input: True면 건물시가표준액 수동 확인 필요
        retrieved_at: 조회 시각 (UTC)
    """

    source: str
    price: int
    price_type: str
    rank: int
    raw_data: dict
    cached: bool = field(default=False)
    requires_manual_input: bool = field(default=False)
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
