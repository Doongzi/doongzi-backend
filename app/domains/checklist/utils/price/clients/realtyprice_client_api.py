"""공시가격 알리미(RealtyPrice) 클라이언트.

국토교통부 공시가격 알리미 JSON API에서 공시가격을 조회한다.
5가지 조회를 하나의 클라이언트에서 담당한다:
현재 커밋 범위에서는 개별단독주택, 개별공시지가 2가지 구현. 
공동주택 추가 예정,
표준단독주택과 표준지공시지가는 추후 필요 시 추가 예정.
  1. 공동주택 공시가격 (아파트, 오피스텔, 연립다세대) — townPriceListPastYearMap.search
  2. 개별단독주택 공시가격 (단독, 다가구) — hpiSearchListApi.search
  3. 표준단독주택 공시가격 — hpsSearchList.search
  4. 개별공시지가 (토지 ㎡당 가격 — Rank 6용) — gsiSearchListApi.search
  5. 표준지공시지가 — gssSearchList.search

API: realtyprice.kr (JSON)
필요 주소키: PNU 코드 (19자리)에서 reg/eub/san/bun1/bun2 추출
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime

import httpx

from app.domains.checklist.utils.price.clients import ClientFactory
from app.domains.checklist.utils.price.clients.base_client import BaseClient
from app.domains.checklist.utils.price.enums import PriceSource
from app.domains.checklist.utils.price.schemas import EnrichedPriceQuery, PriceResult

logger = logging.getLogger("price.client.realtyprice")


@ClientFactory.register(PriceSource.REALTYPRICE)
class RealtyPriceClient(BaseClient):
    """공시가격 알리미 JSON API 조회.

    - JSON API 기반 (HTML 파싱 아님)
    - PNU 코드에서 reg/eub/san/bun1/bun2 추출
    - housing_type에 따라 분기:
      - 공동주택 (아파트, 연립다세대) → townPriceListPastYearMap.search
      - 단독/다가구 → hpiSearchListApi.search
      - Rank 6 토지 → gsiSearchListApi.search
    """

    BASE_URL = "https://www.realtyprice.kr"
    SEARCH_BASE = f"{BASE_URL}/notice/search"

    @property
    def source_name(self) -> str:
        return "realtyprice"

    @property
    def source(self) -> PriceSource:
        return PriceSource.REALTYPRICE

    @property
    def base_url(self) -> str:
        return self.BASE_URL

    @property
    def is_crawling(self) -> bool:
        return False

    # ──────────────────────────────────────────
    # 공통 유틸
    # ──────────────────────────────────────────

    @staticmethod
    def _parse_pnu(pnu_code: str) -> dict[str, str]:
        """PNU 코드(19자리)에서 API 파라미터를 추출한다.

        Input:
            pnu_code (str): 19자리 PNU 코드

        Output:
            dict[str, str]: reg, eub, san, bun1, bun2 키를 가진 딕셔너리

        Exception:
            없음 (슬라이싱만 수행)

        Description:
            - PNU 구조: 시도시군구(5) + 법정동(5) + 산여부(1) + 본번(4) + 부번(4)
            - 예: "1168010100101230045" → reg="11680", eub="10100", san="1", bun1="0123", bun2="0045"
        """
        return {
            "reg": pnu_code[:5],
            "eub": pnu_code[5:10],
            "san": pnu_code[10],
            "bun1": pnu_code[11:15],
            "bun2": pnu_code[15:19],
        }

    @staticmethod
    def _parse_price_value(text: str) -> int | None:
        """콤마 포함 가격 문자열을 int(원)로 변환한다.

        Input:
            text (str): 가격 문자열 (예: "1,126,000,000")

        Output:
            int | None: 원 단위 정수, 빈 문자열이면 None

        Exception:
            없음

        Description:
            - API 응답은 항상 원 단위이므로 만원 변환 없이 숫자만 추출한다.
            - 예: "1,126,000,000" → 1_126_000_000
        """
        if not text:
            return None
        cleaned = re.sub(r"[^\d]", "", text.strip())
        return int(cleaned) if cleaned else None

    async def _get_json(self, endpoint: str, params: dict) -> dict:
        """realtyprice API를 호출하고 JSON 응답을 반환한다.

        Input:
            endpoint (str): API 엔드포인트 (예: "hpiSearchListApi.search")
            params (dict): 쿼리 파라미터

        Output:
            dict: JSON 응답 딕셔너리

        Exception:
            httpx.HTTPStatusError: HTTP 상태 코드가 4xx/5xx인 경우

        Description:
            - SEARCH_BASE URL에 endpoint를 붙여 GET 요청을 수행한다.
        """
        resp = await self.http_client.get(
            f"{self.SEARCH_BASE}/{endpoint}",
            params=params,
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def _extract_list(data: dict) -> list[dict]:
        """API 응답에서 model.list를 안전하게 추출한다.

        Input:
            data (dict): API 응답 JSON

        Output:
            list[dict]: 추출된 리스트, 없으면 빈 리스트

        Exception:
            없음

        Description:
            - 응답 구조: {"model": {"list": [...], "totalCnt": N}, "viewName": "jsonView"}
            - list가 null이면 빈 리스트를 반환한다.
        """
        model = data.get("model") or {}
        items = model.get("list")
        return items if isinstance(items, list) else []

    # ──────────────────────────────────────────
    # _do_fetch: housing_type 분기
    # ──────────────────────────────────────────

    async def _do_fetch(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """housing_type에 따라 적절한 공시가격을 조회한다.

        Input:
            query (EnrichedPriceQuery): 주소, 주거유형, 전용면적 정보 포함

        Output:
            PriceResult | None: 조회 결과, 실패 시 None

        Exception:
            없음 (내부에서 처리)

        Description:
            - 단독/다가구 → _fetch_individual_house_price
            - 공동주택 → _fetch_apartment_price
        """
        if query.housing_type.is_detached_like:
            return await self._fetch_individual_house_price(query)
        else:
            return await self._fetch_apartment_price(query)

    # ──────────────────────────────────────────
    # 1. 공동주택 공시가격 (아파트, 오피스텔, 연립다세대)
    #    Endpoint: townPriceListPastYearMap.search
    #    응답 필드: notice_amt(원), priv_area(㎡), notice_date_name
    # ──────────────────────────────────────────

    async def _fetch_apartment_price(
        self,
        query: EnrichedPriceQuery,
    ) -> PriceResult | None:
        """공동주택 공시가격을 조회한다.

        Input:
            query (EnrichedPriceQuery): 주소, 전용면적 정보 포함

        Output:
            PriceResult | None: 공시가격 결과, 없으면 None

        Exception:
            없음 (내부에서 처리)

        Description:
            - townPriceListPastYearMap.search는 전체 연도 이력을 한 번에 반환한다.
            - 최신 연도 중 exclusive_area에 가장 가까운 항목을 매칭한다.
        """
        current_year = datetime.now(UTC).year

        params = {
            "apt_code": getattr(query.address, "apt_code", "") or "",
            "dong_code": getattr(query.address, "dong_code", "") or "",
            "ho_code": getattr(query.address, "ho_code", "") or "",
            "year": str(current_year),
            "notice_date": "",
            "gbn": "0",
            "page_no": "1",
            "tabGbn": "Text",
        }

        data = await self._get_json("townPriceListPastYearMap.search", params)
        items = self._extract_list(data)

        # 최신 연도부터 매칭 시도
        price = self._match_apartment_price(items, query.exclusive_area, current_year)
        if price is None:
            price = self._match_apartment_price(
                items, query.exclusive_area, current_year - 1
            )

        if price is None:
            logger.info(
                "[REALTYPRICE] 공동주택 공시가격 결과 없음: PNU=%s",
                query.address.pnu_code,
            )
            return None

        return PriceResult(
            source=self.source_name,
            price=price,
            price_type="공동주택공시가격",
            raw_data={"pnu": query.address.pnu_code, "year": current_year},
            retrieved_at=datetime.now(UTC),
        )

    def _match_apartment_price(
        self,
        items: list[dict],
        exclusive_area: float,
        year: int,
    ) -> int | None:
        """공동주택 목록에서 해당 연도 + 전용면적 가장 가까운 항목의 가격을 반환한다.

        Input:
            items (list[dict]): API model.list 배열
            exclusive_area (float): 대상 전용면적 (㎡)
            year (int): 대상 공시연도

        Output:
            int | None: 가격(원) 또는 None

        Exception:
            없음

        Description:
            - notice_date_name에서 연도를 확인하고, priv_area로 면적 차이를 계산한다.
            - 면적 차이가 가장 작은 항목의 notice_amt를 반환한다.
        """
        best_price: int | None = None
        min_diff = float("inf")

        for item in items:
            try:
                notice_date = item.get("notice_date_name", "")
                if str(year) not in notice_date:
                    continue

                area_text = item.get("priv_area", "")
                area = float(re.sub(r"[^\d.]", "", area_text))
                diff = abs(area - exclusive_area)

                notice_amt = item.get("notice_amt", "")
                price = self._parse_price_value(notice_amt)

                if price is not None and diff < min_diff:
                    min_diff = diff
                    best_price = price
            except (ValueError, TypeError):
                continue

        return best_price

    # ──────────────────────────────────────────
    # 2. 개별단독주택 공시가격 (단독, 다가구)
    #    Endpoint: hpiSearchListApi.search
    #    응답 필드: hprice(원)
    # ──────────────────────────────────────────

    async def _fetch_individual_house_price(
        self,
        query: EnrichedPriceQuery,
    ) -> PriceResult | None:
        """개별단독주택 공시가격을 조회한다.

        Input:
            query (EnrichedPriceQuery): PNU 코드가 포함된 주소 정보

        Output:
            PriceResult | None: 공시가격 결과, 없으면 None

        Exception:
            없음 (내부에서 처리)

        Description:
            - hpiSearchListApi.search 엔드포인트를 사용한다.
            - 현재 연도 조회 실패 시 전년도로 Fallback한다.
        """
        pnu = self._parse_pnu(query.address.pnu_code)
        current_year = datetime.now(UTC).year

        params = {
            "reg": pnu["reg"],
            "eub": pnu["eub"],
            "san": pnu["san"],
            "bun1": pnu["bun1"],
            "bun2": pnu["bun2"],
            "year": str(current_year),
            "gbn": "1",
            "road_code": "",
            "build_bun1": "",
            "build_bun2": "",
            "page_no": "1",
            "tabGbn": "Text",
        }

        data = await self._get_json("hpiSearchListApi.search", params)
        items = self._extract_list(data)

        if not items:
            # Fallback: 전년도
            params["year"] = str(current_year - 1)
            data = await self._get_json("hpiSearchListApi.search", params)
            items = self._extract_list(data)

        if not items:
            logger.info(
                "[REALTYPRICE] 개별단독주택 공시가격 없음: PNU=%s",
                query.address.pnu_code,
            )
            return None

        item = items[0]
        price = self._parse_price_value(item.get("hprice", ""))
        if price is None:
            return None

        return PriceResult(
            source=self.source_name,
            price=price,
            price_type="개별단독주택공시가격",
            raw_data={"pnu": query.address.pnu_code, "year": int(params["year"])},
            retrieved_at=datetime.now(UTC),
        )

    # ──────────────────────────────────────────
    # 3. 개별공시지가 (토지 — Rank 6용)
    #    Endpoint: gsiSearchListApi.search
    #    응답 필드: gakuka_w (원/㎡)
    # ──────────────────────────────────────────

    async def fetch_land_price(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """개별공시지가를 조회한다 (Rank 6 / 토지+건물 합산용).

        Input:
            query (EnrichedPriceQuery): PNU 코드가 포함된 주소 정보

        Output:
            PriceResult | None: 공시지가 결과 (원/㎡), 없으면 None

        Exception:
            없음 (내부에서 catch하여 None 반환)

        Description:
            - Service가 Rank 6 처리 시 직접 호출한다.
            - BaseClient.fetch_price()를 통하지 않으므로 별도 에러 처리 포함.
        """
        try:
            return await self._fetch_individual_land_price(query)
        except httpx.HTTPError as e:
            logger.warning("[REALTYPRICE] 개별공시지가 HTTP 요청 실패: %s", e)
            return None
        except (ValueError, TypeError, KeyError) as e:
            logger.warning("[REALTYPRICE] 개별공시지가 응답 파싱 실패: %s", e)
            return None

    async def _fetch_individual_land_price(
        self,
        query: EnrichedPriceQuery,
    ) -> PriceResult | None:
        """개별공시지가를 조회한다.

        Input:
            query (EnrichedPriceQuery): PNU 코드가 포함된 주소 정보

        Output:
            PriceResult | None: 공시지가 결과 (원/㎡), 없으면 None

        Exception:
            없음 (내부에서 처리)

        Description:
            - gsiSearchListApi.search 엔드포인트를 사용한다.
            - 현재 연도 조회 실패 시 전년도로 Fallback한다.
        """
        pnu = self._parse_pnu(query.address.pnu_code)
        current_year = datetime.now(UTC).year

        params = {
            "reg": pnu["reg"],
            "eub": pnu["eub"],
            "san": pnu["san"],
            "bun1": pnu["bun1"],
            "bun2": pnu["bun2"],
            "year": str(current_year),
            "gbn": "1",
            "page_no": "1",
            "tabGbn": "Text",
        }

        data = await self._get_json("gsiSearchListApi.search", params)
        items = self._extract_list(data)

        if not items:
            # Fallback: 전년도
            params["year"] = str(current_year - 1)
            data = await self._get_json("gsiSearchListApi.search", params)
            items = self._extract_list(data)

        if not items:
            logger.info(
                "[REALTYPRICE] 개별공시지가 없음: PNU=%s",
                query.address.pnu_code,
            )
            return None

        # 최신 데이터 (첫 번째 항목)
        item = items[0]
        price = self._parse_price_value(item.get("gakuka_w", ""))
        if price is None:
            return None

        return PriceResult(
            source=self.source_name,
            price=price,
            price_type="개별공시지가",
            raw_data={
                "pnu": query.address.pnu_code,
                "year": int(params["year"]),
                "unit": "원/㎡",
            },
            retrieved_at=datetime.now(UTC),
        )

    # ──────────────────────────────────────────
    # Health Check
    # ──────────────────────────────────────────

    async def health_check(self) -> bool:
        """공시가격 알리미 API 가용성을 확인한다.

        Input:
            없음

        Output:
            bool: API 정상 응답 여부

        Exception:
            없음 (내부에서 catch)

        Description:
            - 표준지공시지가 API(gssSearchList.search)로 간단 조회를 시도한다.
        """
        try:
            data = await self._get_json(
                "gssSearchList.search",
                {
                    "sreg": "11200",
                    "seub": "10200",
                    "year": "2025",
                    "gbn": "1",
                    "page_no": "1",
                    "tabGbn": "Text",
                },
            )
            return "model" in data
        except (httpx.HTTPError, Exception):
            return False
