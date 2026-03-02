"""건축물대장 조회 클라이언트.

프론트엔드에서 카카오 주소 API로 입력받은 주소 정보를 바탕으로
국토부 건축물대장 API(getBrTitleInfo)를 호출하여 원본 응답을 반환한다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger("building_ledger")


def _clean(value: str | None) -> str | None:
    """공백만 있는 문자열을 None으로 정리한다."""
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _format_date(value: str | None) -> str | None:
    """'YYYYMMDD' 형식을 'YYYY-MM-DD'로 변환한다."""
    if not value or not value.strip():
        return None
    v = value.strip()
    if len(v) == 8 and v.isdigit():
        return f"{v[:4]}-{v[4:6]}-{v[6:]}"
    return v


BUILDING_LEDGER_URL = "http://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
BUILDING_LEDGER_TIMEOUT = 30.0


class BuildingLedgerError(Exception):
    """건축물대장 조회 실패 시 발생하는 예외.

    Input:
        address (str): 조회 요청 주소
        reason (str): 실패 사유

    Output:
        없음

    Exception:
        없음
    """

    def __init__(self, address: str, reason: str) -> None:
        self.address = address
        self.reason = reason
        super().__init__(f"[{address}] {reason}")


@dataclass
class KakaoAddressInfo:
    """카카오 주소 API에서 추출한 건축물대장 조회용 정보.

    프론트엔드에서 카카오 우편번호 서비스 응답의 address 객체를 파싱하여 전달한다.

    Fields:
        b_code (str): 법정동코드 10자리 (address.b_code)
        main_address_no (str): 본번 (address.main_address_no)
        sub_address_no (str): 부번 (address.sub_address_no, 없으면 "0")
        mountain_yn (str): 산여부 ("Y" | "N") (address.mountain_yn)
        road_address (str): 표시용 도로명주소 (road_address.address_name)
    """

    b_code: str
    main_address_no: str
    sub_address_no: str
    mountain_yn: str
    road_address: str


class BuildingLedgerClient:
    """건축물대장 조회 클라이언트.

    카카오 주소 API 응답 정보를 입력받아 건축물대장 API를 호출하고
    원본 응답 dict를 반환한다.
    """

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        service_key: str,
    ) -> None:
        """클라이언트를 초기화한다.

        Input:
            http_client (httpx.AsyncClient): 공유 HTTP 클라이언트
            service_key (str): 국토부 건축물대장 API 서비스키

        Output:
            없음

        Exception:
            없음
        """
        self.http_client = http_client
        self.service_key = service_key

    async def fetch(self, kakao_info: KakaoAddressInfo) -> dict:
        """건축물대장 원본 응답을 조회한다.

        Input:
            kakao_info (KakaoAddressInfo): 카카오 주소 API에서 추출한 주소 정보

        Output:
            dict: 건축물대장 API 원본 응답

        Exception:
            BuildingLedgerError: API 호출 실패 또는 응답 파싱 실패
        """
        params = self._build_params(kakao_info)

        try:
            resp = await self.http_client.get(
                BUILDING_LEDGER_URL,
                params=params,
                timeout=BUILDING_LEDGER_TIMEOUT,
            )
            resp.raise_for_status()
        except httpx.HTTPError as e:
            raise BuildingLedgerError(
                kakao_info.road_address, f"건축물대장 API 호출 실패: {e}"
            ) from e

        try:
            data = resp.json()
        except Exception as e:
            # 인증 오류 등 XML로 내려오는 경우 대비
            raise BuildingLedgerError(
                kakao_info.road_address,
                f"응답 파싱 실패 (XML?): {resp.text[:200]}",
            ) from e

        logger.info("건축물대장 조회 성공: %s", kakao_info.road_address)
        return data

    @staticmethod
    def parse_for_llm(raw: dict) -> list[dict]:
        """건축물대장 원본 응답에서 LLM 분석에 필요한 필드만 추출한다.

        Input:
            raw (dict): fetch()가 반환한 건축물대장 API 원본 응답

        Output:
            list[dict]: 건물별 필터링된 정보 목록. 각 항목은 LLM에 넘길 한국어 키-값 쌍.

        Exception:
            없음 (파싱 실패 시 빈 리스트 반환)

        Description:
            - item이 단일 dict인 경우(totalCount=1)와 list인 경우를 모두 처리한다.
            - 공백 문자열(" ")은 None으로 정리한다.
            - useAprDay는 "YYYYMMDD" → "YYYY-MM-DD"로 변환한다.
        """
        try:
            items = raw["response"]["body"]["items"]["item"]
        except (KeyError, TypeError):
            logger.warning("건축물대장 응답 파싱 실패: items 없음")
            return []

        # API는 결과가 1건이면 dict, 2건 이상이면 list로 내려줌
        if isinstance(items, dict):
            items = [items]

        result = []
        for item in items:
            result.append(
                {
                    "도로명주소": _clean(item.get("newPlatPlc")),
                    "건물명": _clean(item.get("bldNm")),
                    "동명": _clean(item.get("dongNm")),
                    "건물종류": _clean(item.get("regstrKindCdNm")),
                    "주용도": _clean(item.get("mainPurpsCdNm")),
                    "기타용도": _clean(item.get("etcPurps")),
                    "사용승인일": _format_date(item.get("useAprDay")),
                    "지상층수": item.get("grndFlrCnt"),
                    "지하층수": item.get("ugrndFlrCnt"),
                    "세대수": item.get("hhldCnt"),
                    "연면적(㎡)": item.get("totArea"),
                }
            )

        return result

    def _build_params(self, kakao_info: KakaoAddressInfo) -> dict:
        """카카오 주소 정보를 건축물대장 API 파라미터로 변환한다.

        Input:
            kakao_info (KakaoAddressInfo): 카카오 주소 API 응답 정보

        Output:
            dict: 건축물대장 API 요청 파라미터

        Exception:
            없음

        Description:
            - b_code(10자리) 앞 5자리 → sigunguCd, 뒤 5자리 → bjdongCd
            - mountain_yn == "Y" → platGbCd = "1"(산), 그 외 → "0"(대지)
            - main_address_no → bun (4자리 zero-padding)
            - sub_address_no → ji (4자리 zero-padding)
        """
        sigungu_cd = kakao_info.b_code[:5]
        bjdong_cd = kakao_info.b_code[5:]
        plat_gb_cd = "1" if kakao_info.mountain_yn == "Y" else "0"
        bun = kakao_info.main_address_no.zfill(4)
        ji = (kakao_info.sub_address_no or "0").zfill(4)

        logger.info(
            "파라미터 변환: sigunguCd=%s bjdongCd=%s platGbCd=%s bun=%s ji=%s",
            sigungu_cd,
            bjdong_cd,
            plat_gb_cd,
            bun,
            ji,
        )

        return {
            "serviceKey": self.service_key,
            "sigunguCd": sigungu_cd,
            "bjdongCd": bjdong_cd,
            "platGbCd": plat_gb_cd,
            "bun": bun,
            "ji": ji,
            "_type": "json",
            "numOfRows": 10,
            "pageNo": 1,
        }
