"""실거래가 조회 클라이언트.

국토교통부 실거래가 공개 API를 통해 최근 매매 실거래가를 조회한다.
그룹 A Rank 4, 그룹 B Rank 3 소스로 사용된다.
HUG 가이드라인 기준 "등기부등본 1년 이내 최근 매매 거래가액"에 대응한다.

API: 국토교통부 실거래가 공개 API (data.go.kr)
필요 주소키: 시군구코드(5자리) + 본번 + 부번
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx

from app.domains.checklist.utils.price.address import ResolvedAddress
from app.domains.checklist.utils.price.clients import ClientFactory
from app.domains.checklist.utils.price.clients.base_client import BaseClient
from app.domains.checklist.utils.price.enums import HousingType, PriceSource
from app.domains.checklist.utils.price.schemas import EnrichedPriceQuery, PriceResult

logger = logging.getLogger("price.client.real_transaction")

# 국토교통부 실거래가 API 엔드포인트
# 주택유형별 서비스 URL이 다름
_API_ENDPOINTS = {
    "apartment": "http://apis.data.go.kr/1613000/RTMSDataSvcAptTrade/getRTMSDataSvcAptTrade",
    "officetel": "http://apis.data.go.kr/1613000/RTMSDataSvcNrgTrade/getRTMSDataSvcNrgTrade",  # 상업업무용 부동산
    "rowhouse": "http://apis.data.go.kr/1613000/RTMSDataSvcRHTrade/getRTMSDataSvcRHTrade",
    "detached": "http://apis.data.go.kr/1613000/RTMSDataSvcSHTrade/getRTMSDataSvcSHTrade",
}

# 전용면적 허용 오차 (㎡)
_AREA_TOLERANCE_SQM = 3.0

# Health Check용 기본 시군구 코드 (강남구)
_HEALTH_CHECK_SIGUNGU = "11680"

# HousingType → API 엔드포인트 매핑
_HOUSING_TYPE_ENDPOINT: dict[HousingType, str] = {
    HousingType.APARTMENT: "apartment",
    HousingType.OFFICETEL: "officetel",
    HousingType.SENIOR_WELFARE: "apartment",
    HousingType.ROWHOUSE: "rowhouse",
    HousingType.MULTI_FAMILY: "rowhouse",
    HousingType.DETACHED: "detached",
    HousingType.MULTI_UNIT: "detached",
}


@ClientFactory.register(PriceSource.REAL_TRANSACTION)
class RealTransactionClient(BaseClient):
    """국토교통부 실거래가 조회.

    - 공공데이터포털 Open API 기반
    - 시군구코드 + 년월로 실거래 내역 조회
    - 본번/부번 + 전용면적으로 필터링하여 1년 이내 최근 거래가 반환
    """

    BASE_URL = "http://apis.data.go.kr"

    def __init__(self, http_client: httpx.AsyncClient, api_key: str = "") -> None:
        super().__init__(http_client)
        self.api_key = api_key

    @property
    def source_name(self) -> str:
        return "real_transaction"

    @property
    def source(self) -> PriceSource:
        return PriceSource.REAL_TRANSACTION

    @property
    def base_url(self) -> str:
        return self.BASE_URL

    @property
    def is_crawling(self) -> bool:
        return False

    def _extract_address_key(self, address: ResolvedAddress) -> dict:
        return {
            "sigungu_code": address.sigungu_code,
            "bonbun": address.bonbun,
            "bubun": address.bubun,
        }

    async def _do_fetch(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """실거래가를 조회한다.

        최근 12개월을 역순으로 순회하며 해당 주소의 거래 내역을 찾는다.
        가장 최근 거래가를 반환한다.
        """
        addr_key = self._extract_address_key(query.address)
        endpoint_key = _HOUSING_TYPE_ENDPOINT.get(query.housing_type)
        if endpoint_key is None:
            logger.warning("[REAL_TX] 미지원 주택유형: %s", query.housing_type)
            return None

        api_url = _API_ENDPOINTS[endpoint_key]

        # 최근 12개월을 역순으로 조회 (최신 → 과거)
        now = datetime.now(UTC)
        for month_offset in range(12):
            # 월 단위 차감 (timedelta 대신 산술 연산으로 정확한 월 계산)
            year = now.year
            month = now.month - month_offset
            while month <= 0:
                month += 12
                year -= 1
            deal_ymd = f"{year}{month:02d}"

            result = await self._fetch_month(
                api_url=api_url,
                sigungu_code=addr_key["sigungu_code"],
                deal_ymd=deal_ymd,
                bonbun=addr_key["bonbun"],
                bubun=addr_key["bubun"],
                exclusive_area=query.exclusive_area,
                building_name=query.address.building_name,
            )

            if result is not None:
                return result

        logger.info(
            "[REAL_TX] 1년 이내 실거래 내역 없음: sigungu=%s", addr_key["sigungu_code"]
        )
        return None

    async def _fetch_month(
        self,
        api_url: str,
        sigungu_code: str,
        deal_ymd: str,
        bonbun: str,
        bubun: str,
        exclusive_area: float,
        building_name: str | None,
    ) -> PriceResult | None:
        """특정 월의 실거래 내역을 조회하고 주소 매칭을 수행한다."""
        # URL 직접 구성 (Encoding Key 사용 시 재인코딩 방지)
        full_url = (
            f"{api_url}"
            f"?serviceKey={self.api_key}"
            f"&LAWD_CD={sigungu_code}"
            f"&DEAL_YMD={deal_ymd}"
            f"&pageNo=1"
            f"&numOfRows=100"
            f"&_type=json"
        )

        resp = await self.http_client.get(full_url, timeout=self.timeout)
        resp.raise_for_status()

        data = resp.json()

        # 공공데이터 API 응답 코드 확인 (200 OK여도 body에 에러가 있을 수 있음)
        # 성공 코드: "00" 또는 "000" (API마다 다름)
        header = data.get("response", {}).get("header", {})
        result_code = header.get("resultCode")
        if result_code and result_code not in ("00", "000"):
            result_msg = header.get("resultMsg", "Unknown error")
            logger.warning(
                "[REAL_TX] API 에러 응답: code=%s, msg=%s, deal_ymd=%s",
                result_code,
                result_msg,
                deal_ymd,
            )
            return None

        response_body = data.get("response", {}).get("body", {})
        items_wrapper = response_body.get("items", {})

        # items가 빈 문자열("")이거나 None인 경우 처리
        if not items_wrapper or isinstance(items_wrapper, str):
            logger.debug("[REAL_TX] 해당 월 거래 내역 없음: deal_ymd=%s", deal_ymd)
            return None

        items = items_wrapper.get("item", [])

        if not items:
            return None

        # 단일 항목인 경우 list로 변환
        if isinstance(items, dict):
            items = [items]

        # 본번/부번 + 전용면적으로 매칭
        matched = self._filter_items(
            items,
            bonbun,
            bubun,
            exclusive_area,
            building_name,
        )

        if not matched:
            logger.debug(
                "[REAL_TX] 매칭 건 없음: deal_ymd=%s, bonbun=%s, bubun=%s, area=%.2f",
                deal_ymd,
                bonbun,
                bubun,
                exclusive_area,
            )
            return None

        # 가장 최근 거래 선택
        latest = max(matched, key=lambda x: self._extract_deal_date(x))
        price = self._extract_price(latest)

        if price is None:
            return None

        return PriceResult(
            source=self.source_name,
            price=price,
            price_type="실거래가",
            raw_data={
                "deal_ymd": deal_ymd,
                "deal_amount": latest.get("거래금액") or latest.get("dealAmount"),
                "exclusive_area": latest.get("전용면적") or latest.get("excluUseAr"),
            },
            retrieved_at=datetime.now(UTC),
        )

    def _filter_items(
        self,
        items: list[dict],
        bonbun: str,
        bubun: str,
        exclusive_area: float,
        building_name: str | None,
    ) -> list[dict]:
        """본번/부번 + 전용면적으로 거래 내역을 필터링한다."""
        results = []

        for item in items:
            # 본번/부번 매칭 (한글/영문 키 모두 지원)
            item_bonbun = str(item.get("지번") or item.get("jibun") or "").strip()
            # 부번은 별도 키로 있거나, 지번에 "본번-부번" 형태로 포함될 수 있음
            item_bubun = str(item.get("부번") or item.get("bubun") or "0").strip()

            # 본번이 "123-45" 형태인 경우 분리 (부번이 없을 때만)
            if "-" in item_bonbun and item_bubun == "0":
                parts = item_bonbun.split("-")
                item_bonbun = parts[0].strip()
                item_bubun = parts[1].strip() if len(parts) > 1 else "0"

            # 앞자리 0 제거 후 비교 (API 응답이 "0001" 형태일 수 있음)
            if item_bonbun.lstrip("0") != bonbun.lstrip("0"):
                continue

            if bubun != "0" and item_bubun != "0":
                if item_bubun.lstrip("0") != bubun.lstrip("0"):
                    continue

            # 전용면적/연면적 매칭 (허용 오차 적용)
            # - 아파트/오피스텔/연립다세대: excluUseAr (전용면적)
            # - 단독/다가구: totalFloorAr (연면적)
            area_raw = (
                item.get("전용면적")
                or item.get("excluUseAr")
                or item.get("totalFloorAr")
            )
            if area_raw is not None:
                try:
                    area = float(str(area_raw).strip())
                    if abs(area - exclusive_area) > _AREA_TOLERANCE_SQM:
                        continue
                except (ValueError, TypeError):
                    pass

            results.append(item)

        return results

    @staticmethod
    def _extract_deal_date(item: dict) -> str:
        """거래일을 YYYYMMDD 문자열로 추출한다."""
        year = str(item.get("년") or item.get("dealYear") or "0000")
        month = str(item.get("월") or item.get("dealMonth") or "00").zfill(2)
        day = str(item.get("일") or item.get("dealDay") or "00").zfill(2)
        return f"{year}{month}{day}"

    @staticmethod
    def _extract_price(item: dict) -> int | None:
        """거래금액을 원(int) 단위로 추출한다."""
        raw = item.get("거래금액") or item.get("dealAmount")
        if raw is None:
            return None

        try:
            # 실거래가 API는 만원 단위 (예: "65,000" = 6.5억)
            cleaned = str(raw).replace(",", "").strip()
            return int(cleaned) * 10_000
        except (ValueError, TypeError):
            return None

    async def health_check(self) -> bool:
        """실거래가 API 가용성 확인."""
        try:
            # 전월 기준으로 조회 (데이터가 확실히 존재하는 기간)
            now = datetime.now(UTC)
            year = now.year
            month = now.month - 1
            if month <= 0:
                month = 12
                year -= 1
            deal_ymd = f"{year}{month:02d}"

            # URL 직접 구성 (Encoding Key 사용 시 재인코딩 방지)
            full_url = (
                f"{_API_ENDPOINTS['apartment']}"
                f"?serviceKey={self.api_key}"
                f"&LAWD_CD={_HEALTH_CHECK_SIGUNGU}"
                f"&DEAL_YMD={deal_ymd}"
                f"&numOfRows=1"
                f"&_type=json"
            )
            resp = await self.http_client.get(full_url, timeout=self.timeout)
            return resp.status_code == 200
        except httpx.HTTPError:
            return False
