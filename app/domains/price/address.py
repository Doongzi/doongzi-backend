"""Price 모듈 주소 데이터 클래스.

행정안전부 Juso API로 정규화된 주소 정보를 담는 불변 데이터 클래스이다.
이 모듈은 다른 price 모듈에 의존하지 않는 독립 모듈이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ResolvedAddress:
    """정규화된 주소 정보.

    JusoClient가 사용자 입력 주소를 Juso API로 조회하여 생성한다.
    frozen=True로 불변 보장 — 생성 이후 필드 수정 불가.

    Attributes:
        road_address: 전체 도로명주소 (예: "서울특별시 강남구 테헤란로 427")
        jibun_address: 전체 지번주소 (예: "서울특별시 강남구 삼성동 159")
        pnu_code: PNU 코드 19자리 (법정동코드10 + 산여부1 + 본번4 + 부번4)
        bjdong_code: 법정동코드 10자리
        sigungu_code: 시군구코드 5자리 (법정동코드 앞 5자리)
        sido: 시도명 (예: "서울특별시")
        sigungu: 시군구명 (예: "강남구")
        bjdong: 읍면동명 (예: "삼성동")
        bonbun: 지번 본번 문자열 (예: "159")
        bubun: 지번 부번 문자열 (예: "0")
        building_name: 건물명 — 없으면 None (예: "아이파크")
        dong: 사용자 입력 동 정보 (아파트 동 번호, 예: "101")
        ho: 사용자 입력 호 정보 (예: "1502")
        lat: 위도 WGS84 — 좌표 조회 실패 시 None
        lng: 경도 WGS84 — 좌표 조회 실패 시 None
    """

    road_address: str = field(default="")
    jibun_address: str = field(default="")
    pnu_code: str = field(default="")
    bjdong_code: str = field(default="")
    sigungu_code: str = field(default="")
    sido: str = field(default="")
    sigungu: str = field(default="")
    bjdong: str = field(default="")
    bonbun: str = field(default="")
    bubun: str = field(default="")
    building_name: str | None = field(default=None)
    dong: str | None = field(default=None)
    ho: str | None = field(default=None)
    lat: float | None = field(default=None)
    lng: float | None = field(default=None)
