"""분양가격 조회 클라이언트.

분양가격 정보를 조회하여 HUG 가이드라인 "분양가격의 90%"를 산출하는 데 사용한다.
그룹 A Rank 5 소스로 사용되며, 준공 후 1년 미경과 주택에 한해 적용된다.

API: HUG(주택도시보증공사) 분양이력정보(지역별) Open API
URL: https://www.khug.or.kr/infoDistributionHistory.do
필요 주소키: 지역코드(시도) + 사업명/건물명
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime

import httpx

from app.domains.checklist.utils.price.address import ResolvedAddress
from app.domains.checklist.utils.price.clients import ClientFactory
from app.domains.checklist.utils.price.clients.base_client import BaseClient
from app.domains.checklist.utils.price.enums import PriceSource
from app.domains.checklist.utils.price.schemas import EnrichedPriceQuery, PriceResult

logger = logging.getLogger("price.client.presale")

# 시도코드(행정표준코드 앞 2자리) → HUG 지역코드 매핑
SIDO_TO_HUG_AREA: dict[str, str] = {
    "11": "01",  # 서울특별시
    "26": "02",  # 부산광역시
    "27": "03",  # 대구광역시
    "28": "04",  # 인천광역시
    "29": "05",  # 광주광역시
    "30": "06",  # 대전광역시
    "31": "16",  # 울산광역시
    "36": "10",  # 세종특별자치시 → 충남으로 처리
    "41": "07",  # 경기도
    "42": "08",  # 강원도
    "51": "08",  # 강원특별자치도
    "43": "09",  # 충청북도
    "44": "10",  # 충청남도
    "45": "11",  # 전라북도
    "52": "11",  # 전북특별자치도
    "46": "12",  # 전라남도
    "47": "13",  # 경상북도
    "48": "14",  # 경상남도
    "50": "15",  # 제주특별자치도
}

# HUG 지역코드 → 지역명
HUG_AREA_NAMES: dict[str, str] = {
    "01": "서울특별시",
    "02": "부산광역시",
    "03": "대구광역시",
    "04": "인천광역시",
    "05": "광주광역시",
    "06": "대전광역시",
    "07": "경기도",
    "08": "강원도",
    "09": "충청북도",
    "10": "충청남도",
    "11": "전라북도",
    "12": "전라남도",
    "13": "경상북도",
    "14": "경상남도",
    "15": "제주특별자치도",
    "16": "울산광역시",
}


def get_hug_area_code(sigungu_code: str) -> str | None:
    """
    시군구코드에서 HUG 지역코드를 추출합니다.

    Input:
        sigungu_code (str): 행정표준코드 기반 시군구코드 (5자리, 앞 2자리가 시도코드)

    Output:
        str | None: HUG 지역코드 (2자리), 매핑 실패 시 None

    Exception:
        없음

    Description:
        - 시군구코드 앞 2자리를 시도코드로 사용하여 SIDO_TO_HUG_AREA 매핑을 조회합니다.
    """
    if not sigungu_code or len(sigungu_code) < 2:
        return None
    sido_code = sigungu_code[:2]
    return SIDO_TO_HUG_AREA.get(sido_code)


@ClientFactory.register(PriceSource.PRESALE)
class PresaleClient(BaseClient):
    """HUG 분양이력정보 조회.

    - HUG(주택도시보증공사) Open API 기반
    - 지역코드 + 연도로 분양 이력 조회
    - 사업명/건물명 매칭으로 분양가 추출
    - 반환: 분양가격(원) — 90% 배율은 Service에서 적용
    - 준공 1년 미경과 여부 판단도 Service 담당
    """

    BASE_URL = "https://www.khug.or.kr/infoDistributionHistory.do"

    def __init__(self, http_client: httpx.AsyncClient, api_key: str = "") -> None:
        super().__init__(http_client)
        self.api_key = api_key

    @property
    def source_name(self) -> str:
        return "presale"

    @property
    def source(self) -> PriceSource:
        return PriceSource.PRESALE

    @property
    def base_url(self) -> str:
        return self.BASE_URL

    @property
    def is_crawling(self) -> bool:
        return False

    def _extract_address_key(self, address: ResolvedAddress) -> dict:
        """
        주소에서 HUG API 호출에 필요한 키를 추출합니다.

        Input:
            address (ResolvedAddress): 정규화된 주소 객체

        Output:
            dict: area_code, sigungu, building_name 키를 포함하는 딕셔너리

        Exception:
            없음

        Description:
            - sigungu_code로 HUG 지역코드를 변환합니다.
            - area_code가 None이면 API 호출이 불가능합니다.
        """
        area_code = get_hug_area_code(address.sigungu_code)
        return {
            "area_code": area_code,
            "sigungu": address.sigungu or "",
            "building_name": address.building_name or "",
        }

    async def _do_fetch(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """
        분양가격을 조회합니다.

        Input:
            query (EnrichedPriceQuery): 주소 정보가 포함된 가격 조회 요청 객체

        Output:
            PriceResult | None: 분양가격 결과 객체, 조회 실패 시 None

        Exception:
            없음 (httpx 예외는 상위 BaseClient에서 처리)

        Description:
            - 지역코드 + 연도로 분양 이력 조회 후 사업명/건물명 매칭으로 분양 정보를 검색합니다.
            - 분양가격(원)을 반환하며, 90% 배율은 Service 레이어에서 적용합니다.
            - 최근 2년(현재 연도 + 전년도)을 순서대로 검색합니다.
        """
        addr_key = self._extract_address_key(query.address)

        if addr_key["area_code"] is None:
            logger.info(
                "[PRESALE] 지역코드 변환 실패: sigungu_code=%s",
                query.address.sigungu_code,
            )
            return None

        # 최근 2년간 분양 이력 검색 (현재 연도 + 전년도)
        current_year = datetime.now(UTC).year
        years_to_search = [str(current_year), str(current_year - 1)]

        for year in years_to_search:
            items = await self._fetch_presale_list(addr_key["area_code"], year)
            if not items:
                continue

            # 건물명/사업명 매칭
            matched = self._find_matching_item(
                items,
                addr_key["building_name"],
                addr_key["sigungu"],
            )
            if matched:
                price = self._extract_presale_price(matched)
                if price is None:
                    continue

                return PriceResult(
                    source=self.source_name,
                    price=price,
                    price_type="분양가격",
                    raw_data={
                        "bsu_nm": matched.get("BSU_NM"),
                        "area_nm": matched.get("AREA_DTL_DCD_NM"),
                        "silt_pwn": matched.get("SILT_PWN"),
                        "silt_open_dt": matched.get("SILT_OPEN_DT"),
                        "tot_hoco": matched.get("TOT_HOCO"),
                    },
                    retrieved_at=datetime.now(UTC),
                )

        logger.info(
            "[PRESALE] 분양 정보 없음: area=%s, name=%s",
            addr_key["area_code"],
            addr_key["building_name"],
        )
        return None

    async def _fetch_presale_list(
        self, area_code: str, year: str
    ) -> list[dict] | None:
        """
        HUG 분양이력정보 API를 호출하여 목록을 가져옵니다.

        Input:
            area_code (str): HUG 지역코드 (2자리)
            year (str): 조회 연도 (4자리 문자열)

        Output:
            list[dict] | None: 분양 이력 item 목록, 결과 없거나 실패 시 None

        Exception:
            httpx.HTTPStatusError: HTTP 오류 상태 코드 응답 시 발생

        Description:
            - API_KEY, STDD_YYM, AREA_DCD 파라미터로 HUG Open API를 호출합니다.
            - 응답 XML을 파싱하여 item 목록을 반환합니다.
        """
        params = {
            "API_KEY": self.api_key,
            "STDD_YYM": year,
            "AREA_DCD": area_code,
        }

        resp = await self.http_client.get(
            self.BASE_URL,
            params=params,
            timeout=self.timeout,
        )
        resp.raise_for_status()

        return self._parse_xml_response(resp.text)

    @staticmethod
    def _parse_xml_response(xml_text: str) -> list[dict] | None:
        """
        XML 응답을 파싱하여 item 목록을 반환합니다.

        Input:
            xml_text (str): HUG API 응답 XML 문자열

        Output:
            list[dict] | None: item 목록, API 오류 또는 파싱 실패 시 None

        Exception:
            없음 (내부적으로 처리)

        Description:
            - resultCode가 "00"이 아닌 경우 에러 코드와 메시지를 로그에 기록하고 None을 반환합니다.
            - item이 없으면 빈 리스트를 반환하지 않고 None을 반환합니다.
        """
        try:
            root = ET.fromstring(xml_text)

            # 에러 체크
            result_code = root.findtext(".//resultCode")
            if result_code and result_code != "00":
                result_msg = root.findtext(".//resultMsg") or ""
                logger.warning(
                    "[PRESALE] API 오류 응답: resultCode=%s, resultMsg=%s",
                    result_code,
                    result_msg,
                )
                return None

            items = []
            for item in root.findall(".//item"):
                item_dict = {}
                for child in item:
                    item_dict[child.tag] = child.text
                items.append(item_dict)

            return items if items else None

        except ET.ParseError:
            logger.warning("[PRESALE] XML 파싱 실패")
            return None

    def _find_matching_item(
        self,
        items: list[dict],
        building_name: str,
        sigungu: str,
    ) -> dict | None:
        """
        건물명/사업명으로 매칭되는 항목을 찾습니다.

        Input:
            items (list[dict]): HUG API에서 반환된 분양 이력 item 목록
            building_name (str): 조회할 건물명
            sigungu (str): 시군구명 (우선순위 판별에 사용)

        Output:
            dict | None: 매칭된 item 딕셔너리, 없으면 None

        Exception:
            없음

        Description:
            - 우선순위: (1) 건물명 포함 + 시군구 일치 → (2) 건물명 포함 → (3) 사업명이 건물명 안에 포함
            - for문을 한 번만 순회하여 우선순위별 후보를 수집한 뒤 최우선 후보를 반환합니다.
        """
        if not building_name:
            return None

        normalized_name = self._normalize_name(building_name)

        # 우선순위별 후보 저장: 0=건물명 포함+시군구 일치, 1=건물명 포함, 2=사업명이 건물명 안에 포함
        candidates: list[tuple[int, dict]] = []

        for item in items:
            bsu_nm = item.get("BSU_NM") or ""
            normalized_bsu = self._normalize_name(bsu_nm)
            area_dtl = item.get("AREA_DTL_DCD_NM") or ""

            if normalized_name and normalized_name in normalized_bsu:
                # 시군구 일치 여부에 따라 우선순위 분리
                if sigungu and sigungu in area_dtl:
                    candidates.append((0, item))
                else:
                    candidates.append((1, item))
            elif normalized_bsu and normalized_bsu in normalized_name:
                candidates.append((2, item))

        if not candidates:
            return None

        # 우선순위가 가장 높은(숫자가 작은) 후보 반환
        candidates.sort(key=lambda x: x[0])
        return candidates[0][1]

    @staticmethod
    def _normalize_name(name: str) -> str:
        """
        이름을 정규화합니다 (공백, 특수문자 제거, 소문자).

        Input:
            name (str): 정규화할 문자열

        Output:
            str: 영숫자와 한글만 남긴 소문자 문자열

        Exception:
            없음

        Description:
            - 공백 및 특수문자를 제거하고 소문자로 변환하여 비교에 사용합니다.
        """
        if not name:
            return ""
        # 공백, 특수문자 제거
        normalized = re.sub(r"[^\w가-힣]", "", name)
        return normalized.lower()

    @staticmethod
    def _extract_presale_price(item: dict) -> int | None:
        """
        분양 항목에서 세대당 분양가를 추출합니다.

        Input:
            item (dict): HUG API item 딕셔너리 (SILT_PWN, TOT_HOCO 필드 포함)

        Output:
            int | None: 세대당 분양가 (원 단위), 계산 불가 시 None

        Exception:
            없음 (내부적으로 처리)

        Description:
            - SILT_PWN(총 분양금액, 만원)을 TOT_HOCO(총 세대수)로 나눠 세대당 분양가(원)를 산출합니다.
            - 세대당 분양가 = SILT_PWN / TOT_HOCO * 10,000 (원)
            #TODO TOT_HOCO 로 나누는 것이 맞는지에 대한 불확실 존재(예외 : 디에이치 방배 2.2억). 관련사항 노션에 업로드 완료.
        """
        price_raw = item.get("SILT_PWN")
        tot_hoco_raw = item.get("TOT_HOCO")

        if price_raw is None or tot_hoco_raw is None:
            return None

        try:
            # 쉼표 제거 후 숫자 변환
            total_manwon = int(str(price_raw).replace(",", "").strip())
            tot_hoco = int(str(tot_hoco_raw).replace(",", "").strip())

            if tot_hoco <= 0:
                return None

            # 세대당 분양가 (만원) → 원 변환
            price_per_unit_manwon = total_manwon / tot_hoco
            price = int(price_per_unit_manwon * 10_000)
            return price

        except (ValueError, TypeError, ZeroDivisionError):
            return None

    async def health_check(self) -> bool:
        """
        HUG 분양이력정보 API 가용성을 확인합니다.

        Input:
            없음

        Output:
            bool: API 정상 응답 시 True, 오류 시 False

        Exception:
            없음 (내부적으로 처리)

        Description:
            - 서울(01) 지역 현재 연도 데이터를 요청하여 resultCode가 "00"인지 확인합니다.
            - 데이터가 없더라도 resultCode가 "00"이면 API 서버는 정상으로 판단합니다.
        """
        try:
            current_year = datetime.now(UTC).year
            resp = await self.http_client.get(
                self.BASE_URL,
                params={
                    "API_KEY": self.api_key,
                    "STDD_YYM": str(current_year),
                    "AREA_DCD": "01",  # 서울
                },
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return False

            # 데이터 유무와 무관하게 resultCode가 "00"이면 API 서버 정상으로 판단
            root = ET.fromstring(resp.text)
            result_code = root.findtext(".//resultCode")
            return result_code == "00"

        except (httpx.HTTPError, ET.ParseError):
            return False
