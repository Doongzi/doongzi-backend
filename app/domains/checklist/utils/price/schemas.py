"""Price 모듈 내부 스키마 정의.

시세 조회 과정에서 계층 간 데이터를 전달하는 데이터 클래스를 정의한다.
HTTP 응답 직렬화용 BaseResponse와 무관하며, 내부 데이터 흐름 전용이다.

의존: enums.py (HousingType, PriceSource), address.py (ResolvedAddress)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from app.domains.checklist.utils.price.address import ResolvedAddress
from app.domains.checklist.utils.price.enums import HousingType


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
    """

    address: ResolvedAddress
    housing_type: HousingType
    exclusive_area: float
    dong: str | None = field(default=None)
    ho: str | None = field(default=None)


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
