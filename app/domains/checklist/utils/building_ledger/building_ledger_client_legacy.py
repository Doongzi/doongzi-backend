"""건축물대장 조회 클라이언트.

행안부 Juso Search API로 주소를 법정동코드/본번/부번으로 변환한 뒤,
국토부 건축물대장 API(getBrTitleInfo)를 호출하여 원본 응답을 반환한다.
"""

from __future__ import annotations

import logging

import httpx

logger = logging.getLogger("building_ledger")

JUSO_SEARCH_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
BUILDING_LEDGER_URL = "http://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"

JUSO_TIMEOUT = 10.0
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


class BuildingLedgerClient:
    """건축물대장 조회 클라이언트.

    주소 문자열을 입력받아 Juso API로 법정동코드를 획득하고,
    건축물대장 API를 호출하여 원본 응답 dict를 반환한다.
    """

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        service_key: str,
        juso_api_key: str,
    ) -> None:
        """클라이언트를 초기화한다.

        Input:
            http_client (httpx.AsyncClient): 공유 HTTP 클라이언트
            service_key (str): 국토부 건축물대장 API 서비스키
            juso_api_key (str): 행안부 Juso API 인증키

        Output:
            없음

        Exception:
            없음
        """
        self.http_client = http_client
        self.service_key = service_key
        self.juso_api_key = juso_api_key

    async def fetch(self, address: str) -> dict:
        """주소로 건축물대장 원본 응답을 조회한다.

        Input:
            address (str): 조회할 부동산 주소 (도로명 또는 지번)

        Output:
            dict: 건축물대장 API 원본 응답 (response.items 포함)

        Exception:
            BuildingLedgerError: 주소 변환 실패 또는 건축물대장 API 호출 실패
        """
        juso = await self._resolve_address(address)
        params = self._build_params(juso)

        try:
            resp = await self.http_client.get(
                BUILDING_LEDGER_URL,
                params=params,
                timeout=BUILDING_LEDGER_TIMEOUT,
            )
            resp.raise_for_status()
        except httpx.HTTPError as e:
            raise BuildingLedgerError(address, f"건축물대장 API 호출 실패: {e}") from e

        try:
            data = resp.json()
        except Exception as e:
            # 인증 오류 등 XML로 내려오는 경우 대비
            raise BuildingLedgerError(
                address, f"응답 파싱 실패 (XML?): {resp.text[:200]}"
            ) from e

        logger.info("건축물대장 조회 성공: %s", address)
        return data

    async def _resolve_address(self, address: str) -> dict:
        """Juso Search API로 주소를 법정동코드 정보로 변환한다.

        Input:
            address (str): 사용자 입력 주소 문자열

        Output:
            dict: Juso API 첫 번째 검색 결과 (admCd, lnbrMnnm, lnbrSlno, mtYn 포함)

        Exception:
            BuildingLedgerError: Juso API 호출 실패 또는 검색 결과 없음
        """
        try:
            resp = await self.http_client.get(
                JUSO_SEARCH_URL,
                params={
                    "confmKey": self.juso_api_key,
                    "keyword": address,
                    "resultType": "json",
                    "countPerPage": "1",
                    "currentPage": "1",
                },
                timeout=JUSO_TIMEOUT,
            )
            resp.raise_for_status()
        except httpx.HTTPError as e:
            raise BuildingLedgerError(address, f"Juso API 호출 실패: {e}") from e

        data = resp.json()
        common = data.get("results", {}).get("common", {})
        error_code = common.get("errorCode", "0")
        if error_code != "0":
            error_msg = common.get("errorMessage", "알 수 없는 오류")
            raise BuildingLedgerError(
                address, f"Juso API 에러: [{error_code}] {error_msg}"
            )

        juso_list = data.get("results", {}).get("juso", [])
        if not juso_list:
            raise BuildingLedgerError(address, "주소 검색 결과 없음")

        result = juso_list[0]
        logger.info("주소 변환 성공: %s → %s", address, result.get("roadAddr"))
        return result

    def _build_params(self, juso: dict) -> dict:
        """Juso 검색 결과를 건축물대장 API 파라미터로 변환한다.

        Input:
            juso (dict): Juso Search API 응답의 단일 결과 dict

        Output:
            dict: 건축물대장 API 요청 파라미터

        Exception:
            없음

        Description:
            - admCd(10자리) 앞 5자리 → sigunguCd, 뒤 5자리 → bjdongCd
            - mtYn == "1" (산) → platGbCd = "1", 그 외 → platGbCd = "0"
            - lnbrMnnm → bun (4자리 zero-padding)
            - lnbrSlno → ji (4자리 zero-padding)
        """
        adm_cd = juso.get("admCd", "")
        sigungu_cd = adm_cd[:5]
        bjdong_cd = adm_cd[5:]
        plat_gb_cd = "1" if juso.get("mtYn") == "1" else "0"
        bun = juso.get("lnbrMnnm", "0").zfill(4)
        ji = juso.get("lnbrSlno", "0").zfill(4)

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
