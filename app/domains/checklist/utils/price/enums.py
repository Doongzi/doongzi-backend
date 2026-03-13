"""Price 모듈 열거형 정의.

시세 조회 로직에서 사용하는 도메인 특화 열거형을 정의한다.
"""

from __future__ import annotations

from enum import Enum


class PriceSource(str, Enum):
    """시세 데이터 소스 열거형.

    각 소스는 외부 시세 API 또는 공공 데이터를 나타낸다.
    ClientFactory에서 소스별 클라이언트를 등록/조회할 때 사용한다.

    HUG 가이드라인 기준 우선순위 (그룹 A: 아파트/오피스텔):
        1. KB시세 (KB)
        2. 국세청 기준시가 (HOMETAX) - 오피스텔 전용
        3. 안심전세 참고시세 (SAFE_JEONSE)
        4. 실거래가 (REAL_TRANSACTION)
        5. 분양가격 (PRESALE) - 준공 1년 미경과
        6. 토지+건물 시가표준액 (LAND_VALUE + BUILDING_STANDARD)
    """

    # 공인 시세
    RTECH = "rtech"
    REALTYPRICE = "realtyprice"

    # 공공 데이터
    HOMETAX = "hometax"
    PRESALE = "presale"
    REAL_TRANSACTION = "real_transaction"

    # 참고 시세
    SAFE_JEONSE = "safe_jeonse"


class HousingType(str, Enum):
    """주택유형 열거형.

    HUG 가이드라인에 따른 주택유형 분류.
    그룹 A와 그룹 B로 나뉘며, 각 그룹별로 시세 조회 우선순위가 다르다.

    그룹 A (집합건물):
        - 아파트 (APARTMENT)
        - 오피스텔 (OFFICETEL)
        - 노인복지주택 (SENIOR_WELFARE)

    그룹 B (비집합건물):
        - 연립주택 (ROWHOUSE)
        - 다세대주택 (MULTI_FAMILY)
        - 단독주택 (DETACHED)
        - 다가구주택 (MULTI_UNIT)
    """

    # 그룹 A: 집합건물
    APARTMENT = "apartment"
    OFFICETEL = "officetel"
    SENIOR_WELFARE = "senior_welfare"

    # 그룹 B: 비집합건물
    ROWHOUSE = "rowhouse"
    MULTI_FAMILY = "multi_family"
    DETACHED = "detached"
    MULTI_UNIT = "multi_unit"

    def is_group_a(self) -> bool:
        """그룹 A(집합건물) 여부를 반환한다."""
        return self in {
            HousingType.APARTMENT,
            HousingType.OFFICETEL,
            HousingType.SENIOR_WELFARE,
        }

    def is_group_b(self) -> bool:
        """그룹 B(비집합건물) 여부를 반환한다."""
        return not self.is_group_a()


class TradeType(str, Enum):
    """거래유형 열거형.

    매매와 전세를 구분한다.
    시세 조회 시 거래유형에 따라 다른 API 파라미터를 사용한다.
    """

    SALE = "sale"
    JEONSE = "jeonse"
