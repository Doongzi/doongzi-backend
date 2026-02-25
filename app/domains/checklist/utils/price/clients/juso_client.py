"""행정안전부 주소 API (Juso API) 클라이언트.

사용자 입력 주소를 표준화하고 PNU, 법정동코드 등 코드 체계를 조회한다.
시세 조회 client들이 아닌, address.py의 AddressResolver가 사용하는 인프라 클라이언트이다.

API 문서: https://business.juso.go.kr/addrlink/openApi/apiExplr.do
"""

from __future__ import annotations

import logging

import httpx

from app.domains.checklist.utils.price.address import ResolvedAddress
from app.domains.checklist.utils.price.constants import JUSO_API_TIMEOUT
from app.domains.checklist.utils.price.exceptions import AddressResolutionError

logger = logging.getLogger("price.juso")

# ────────────────────────────────────────────
# Juso API 엔드포인트
# ────────────────────────────────────────────

JUSO_SEARCH_URL = "https://business.juso.go.kr/addrlink/addrLinkApi.do"
JUSO_COORD_URL = "https://business.juso.go.kr/addrlink/addrCoordApi.do"


class JusoClient:
    """행정안전부 주소 검색 API 클라이언트.

    - 도로명주소 검색 API: 자유 형식 주소 → 표준 도로명/지번 주소
    - 좌표제공 API: 표준 주소 → PNU, 법정동코드, 시군구코드 등
    """

    def __init__(self, http_client: httpx.AsyncClient, api_key: str) -> None:
        self.http_client = http_client
        self.api_key = api_key

    async def resolve(
        self,
        keyword: str,
        dong: str | None = None,
        ho: str | None = None,
    ) -> ResolvedAddress:
        """사용자 입력 주소를 ResolvedAddress로 변환한다.

        Args:
            keyword: 사용자 입력 주소 문자열
            dong: 동 (예: "101동")
            ho: 호 (예: "301호")

        Raises:
            AddressResolutionError: Juso API 호출 실패 또는 매칭 결과 없음
        """
        # Step 1: 도로명주소 검색
        search_result = await self._search_address(keyword)

        # Step 2: 좌표/코드 조회
        coord_result = await self._get_coord_info(
            search_result["admCd"],
            search_result["rnMgtSn"],
            search_result["udrtYn"],
            search_result["buldMnnm"],
            search_result["buldSlno"],
        )

        # Step 3: ResolvedAddress 조립
        return self._build_resolved_address(search_result, coord_result, dong, ho)

    async def _search_address(self, keyword: str) -> dict:
        """도로명주소 검색 API 호출.

        Returns:
            Juso API 응답의 첫 번째 검색 결과 dict
        """
        params = {
            "confmKey": self.api_key,
            "keyword": keyword,
            "resultType": "json",
            "countPerPage": "1",
            "currentPage": "1",
        }

        try:
            resp = await self.http_client.get(
                JUSO_SEARCH_URL,
                params=params,
                timeout=JUSO_API_TIMEOUT,
            )
            resp.raise_for_status()
        except httpx.HTTPError as e:
            raise AddressResolutionError(
                keyword, f"Juso 검색 API 호출 실패: {e}"
            ) from e

        data = resp.json()
        results = data.get("results", {})
        common = results.get("common", {})

        # 에러 코드 확인
        error_code = common.get("errorCode", "0")
        if error_code != "0":
            error_msg = common.get("errorMessage", "알 수 없는 오류")
            raise AddressResolutionError(
                keyword, f"Juso API 에러: [{error_code}] {error_msg}"
            )

        juso_list = results.get("juso", [])
        if not juso_list:
            raise AddressResolutionError(keyword, "검색 결과 없음")

        result = juso_list[0]
        logger.info("주소 검색 성공: %s → %s", keyword, result.get("roadAddr"))
        return result

    async def _get_coord_info(
        self,
        adm_cd: str,
        rn_mgt_sn: str,
        udrt_yn: str,
        buld_mnnm: str,
        buld_slno: str,
    ) -> dict:
        """좌표제공(상세정보) API 호출.

        Returns:
            Juso 좌표 API 응답의 첫 번째 결과 dict
        """
        params = {
            "confmKey": self.api_key,
            "admCd": adm_cd,
            "rnMgtSn": rn_mgt_sn,
            "udrtYn": udrt_yn,
            "buldMnnm": buld_mnnm,
            "buldSlno": buld_slno,
            "resultType": "json",
        }

        try:
            resp = await self.http_client.get(
                JUSO_COORD_URL,
                params=params,
                timeout=JUSO_API_TIMEOUT,
            )
            resp.raise_for_status()
        except httpx.HTTPError as e:
            logger.warning("Juso 좌표 API 호출 실패: %s", e)
            return {}

        data = resp.json()
        results = data.get("results", {})
        juso_list = results.get("juso", [])
        return juso_list[0] if juso_list else {}

    def _build_resolved_address(
        self,
        search: dict,
        coord: dict,
        dong: str | None,
        ho: str | None,
    ) -> ResolvedAddress:
        """검색 결과와 좌표 결과를 조합하여 ResolvedAddress를 생성한다."""
        # 법정동코드 (10자리)
        bjdong_code = search.get("admCd", "")
        # 시군구코드 (5자리) = 법정동코드 앞 5자리
        sigungu_code = bjdong_code[:5] if len(bjdong_code) >= 5 else ""

        # 본번/부번
        bonbun = search.get("lnbrMnnm", "0")
        bubun = search.get("lnbrSlno", "0")

        # PNU 코드: 법정동코드(10) + 산여부(1) + 본번(4) + 부번(4) = 19자리
        is_mountain = "2" if search.get("mtYn", "0") == "1" else "1"
        pnu_code = f"{bjdong_code}{is_mountain}{bonbun.zfill(4)}{bubun.zfill(4)}"

        return ResolvedAddress(
            road_address=search.get("roadAddr", ""),
            jibun_address=search.get("jibunAddr", ""),
            pnu_code=pnu_code,
            bjdong_code=bjdong_code,
            sigungu_code=sigungu_code,
            sido=search.get("siNm", ""),
            sigungu=search.get("sggNm", ""),
            bjdong=search.get("emdNm", ""),
            bonbun=bonbun,
            bubun=bubun,
            building_name=search.get("bdNm") or None,
            dong=dong,
            ho=ho,
        )

    async def health_check(self) -> bool:
        """Juso API 가용성 확인."""
        try:
            resp = await self.http_client.get(
                JUSO_SEARCH_URL,
                params={
                    "confmKey": self.api_key,
                    "keyword": "세종특별자치시 한누리대로 411",
                    "resultType": "json",
                    "countPerPage": "1",
                    "currentPage": "1",
                },
                timeout=JUSO_API_TIMEOUT,
            )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False
