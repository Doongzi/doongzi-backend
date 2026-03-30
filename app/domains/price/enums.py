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
        1. 부동산테크 시세 (RTECH)
        2. 공시가격 (REALTYPRICE) / 국세청 기준시가 (HOMETAX) - 오피스텔 전용
        3. 안심전세 참고시세 (SAFE_JEONSE)
        4. 실거래가 (REAL_TRANSACTION)
        5. 분양가격 (PRESALE) - 준공 1년 미경과
        6. 토지+건물 시가표준액 (FALLBACK_MANUAL) - 동사무소 방문 필요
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

    # Fallback (수동 입력 필요)
    FALLBACK_MANUAL = "fallback_manual"


class HousingType(str, Enum):
    """주택유형 열거형.

    HUG 가이드라인에 따른 주택유형 분류.
    그룹 A와 그룹 B로 나뉘며, 각 그룹별로 시세 조회 우선순위가 다르다.

    그룹 A (집합건물):
        - 아파트 (APARTMENT)
        - 오피스텔 (OFFICETEL)

    그룹 B (비집합건물):
        - 연립다세대 (VILLA)
        - 단독주택 (DETACHED)
        - 다가구주택 (DAGAGU)
    """

    # 그룹 A: 집합건물
    APARTMENT = "apartment"
    OFFICETEL = "officetel"

    # 그룹 B: 비집합건물
    VILLA = "villa"
    DETACHED = "detached"
    DAGAGU = "dagagu"

    def is_group_a(self) -> bool:
        """그룹 A(집합건물) 여부를 반환한다."""
        return self in {
            HousingType.APARTMENT,
            HousingType.OFFICETEL,
        }

    def is_group_b(self) -> bool:
        """그룹 B(비집합건물) 여부를 반환한다."""
        return not self.is_group_a()

    @property
    def is_detached_like(self) -> bool:
        """단독/다가구 유형 여부를 반환한다.

        공시가격 조회 시 개별단독주택 API를 사용해야 하는 유형이다.
        """
        return self in {HousingType.DETACHED, HousingType.DAGAGU}

    @property
    def is_villa(self) -> bool:
        """연립다세대 유형 여부를 반환한다.

        공시가격 조회 시 공동주택 API를 사용해야 하는 유형이다.
        """
        return self == HousingType.VILLA


class TradeType(str, Enum):
    """거래유형 열거형.

    매매와 전세를 구분한다.
    시세 조회 시 거래유형에 따라 다른 API 파라미터를 사용한다.
    """

    SALE = "sale"
    JEONSE = "jeonse"


# ────────────────────────────────────────────────────────────────
# PropertyTypeEnum ↔ HousingType 변환
# ────────────────────────────────────────────────────────────────


def property_type_to_housing_type(property_type_code: str) -> HousingType:
    """PropertyTypeEnum.value → HousingType 변환.

    DB의 PROPERTY_TYPE.code 값을 HousingType으로 변환한다.

    Args:
        property_type_code: PropertyTypeEnum의 value (예: "APARTMENT", "VILLA")

    Returns:
        HousingType enum 값

    Raises:
        ValueError: 알 수 없는 property_type_code인 경우
    """
    mapping = {
        "APARTMENT": HousingType.APARTMENT,
        "OFFICETEL": HousingType.OFFICETEL,
        "VILLA": HousingType.VILLA,
        "DETACHED": HousingType.DETACHED,
        "DAGAGU": HousingType.DAGAGU,
    }

    housing_type = mapping.get(property_type_code.upper())
    if housing_type is None:
        raise ValueError(f"알 수 없는 PropertyType: {property_type_code}")

    return housing_type


def housing_type_to_property_type_code(housing_type: HousingType) -> str:
    """HousingType → PropertyTypeEnum.value 변환.

    Args:
        housing_type: HousingType enum 값

    Returns:
        PropertyTypeEnum의 value 문자열
    """
    mapping = {
        HousingType.APARTMENT: "APARTMENT",
        HousingType.OFFICETEL: "OFFICETEL",
        HousingType.VILLA: "VILLA",
        HousingType.DETACHED: "DETACHED",
        HousingType.DAGAGU: "DAGAGU",
    }

    return mapping.get(housing_type, "OTHERS")
