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

from app.domains.price.clients import ClientFactory
from app.domains.price.clients.base_client import BaseClient
from app.domains.price.enums import PriceSource
from app.domains.price.schemas import EnrichedPriceQuery, PriceResult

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
            query (EnrichedPriceQuery): 주소, 전용면적, 동/호 정보 포함

        Output:
            PriceResult | None: 공시가격 결과, 없으면 None

        Description:
            1. 지번으로 아파트 검색 → apt_code, notice_date 획득
            2. 동 목록 조회 → dong_code 매칭
            3. 호 목록 조회 → ho_code 매칭
            4. townPriceListPastYearMap.search로 공시가격 조회
        """
        # Step 1: 지번으로 아파트 검색
        apt_info = await self._search_apartment_by_jibun(query.address)
        if not apt_info:
            logger.info(
                "[REALTYPRICE] 아파트 검색 실패: bjdong=%s, bonbun=%s",
                query.address.bjdong_code,
                query.address.bonbun,
            )
            return None

        apt_code = apt_info["apt_code"]
        notice_date = apt_info["notice_date"]

        # Step 2: 동 코드 매칭
        dong_code = await self._match_dong_code(
            apt_code=apt_code,
            notice_date=notice_date,
            dong=query.dong,
            address=query.address,
        )

        # Step 3: 호 코드 매칭
        ho_code = await self._match_ho_code(
            apt_code=apt_code,
            dong_code=dong_code,
            notice_date=notice_date,
            ho=query.ho,
            address=query.address,
        )

        if not ho_code:
            logger.info(
                "[REALTYPRICE] 호 코드 매칭 실패: apt_code=%s, ho=%s",
                apt_code,
                query.ho,
            )
            return None

        # Step 4: 공시가격 조회
        return await self._fetch_price_with_codes(
            apt_code=apt_code,
            dong_code=dong_code,
            ho_code=ho_code,
            notice_date=notice_date,
            exclusive_area=query.exclusive_area,
            pnu_code=query.address.pnu_code,
        )

    async def _search_apartment_by_jibun(
        self,
        address,
    ) -> dict | None:
        """지번으로 아파트를 검색하여 apt_code를 획득한다.

        Input:
            address: ResolvedAddress (bjdong_code, bonbun, bubun 포함)

        Output:
            dict | None: {"apt_code": str, "notice_date": str} 또는 None
        """
        bjdong_code = address.bjdong_code or ""
        if len(bjdong_code) < 10:
            return None

        reg = bjdong_code[:5]  # 시군구코드
        eub = bjdong_code[5:10]  # 읍면동코드
        bun1 = address.bonbun or "0"
        bun2 = address.bubun or "0"

        current_year = datetime.now(UTC).year

        params = {
            "gbn": "1",  # 지번 검색 모드
            "year": str(current_year),
            "notice_date": "",
            "notice_date_year": "",
            "gbnApt": "",  # 빈값 = 아파트 검색
            "road_reg": reg,
            "road": "",
            "initialword": "",
            "build_bun1": "",
            "build_bun2": "",
            "reg": reg,
            "eub": eub,
            "apt_name": "",
            "bun1": bun1,
            "bun2": bun2,
            "apt_code": "",
            "dong_code": "",
            "ho_code": "",
            "past_yn": "1",
            "init_gbn": "N",
            "searchGbnRoad": "1",
            "searchGbnBunji": "1",
            "searchGbnBunjiYear": "",
        }

        try:
            data = await self._get_json("searchApt.search", params)
            items = self._extract_list(data)

            if not items:
                return None

            first = items[0]
            apt_code = first.get("code")
            notice_date = first.get("notice_date", "")

            if not apt_code:
                return None

            logger.debug(
                "[REALTYPRICE] 아파트 검색 성공: apt_code=%s, notice_date=%s",
                apt_code,
                notice_date,
            )
            return {"apt_code": str(apt_code), "notice_date": notice_date}

        except httpx.HTTPError as e:
            logger.warning("[REALTYPRICE] 아파트 검색 HTTP 오류: %s", e)
            return None

    async def _match_dong_code(
        self,
        apt_code: str,
        notice_date: str,
        dong: str | None,
        address,
    ) -> str:
        """동 코드를 매칭한다.

        Input:
            apt_code: 아파트 코드
            notice_date: 공시기준일
            dong: 사용자 입력 동 (예: "101", "A동")
            address: ResolvedAddress

        Output:
            str: dong_code (기본값 "1")
        """
        bjdong_code = address.bjdong_code or ""
        reg = bjdong_code[:5] if len(bjdong_code) >= 5 else ""
        eub = bjdong_code[5:10] if len(bjdong_code) >= 10 else ""

        current_year = datetime.now(UTC).year

        params = {
            "gbn": "1",
            "year": str(current_year),
            "notice_date": notice_date,
            "notice_date_year": "",
            "gbnApt": "DONG",
            "road_reg": reg,
            "road": "",
            "initialword": "",
            "build_bun1": "",
            "build_bun2": "",
            "reg": reg,
            "eub": eub,
            "apt_name": "",
            "bun1": address.bonbun or "0",
            "bun2": address.bubun or "0",
            "apt_code": apt_code,
            "dong_code": "",
            "ho_code": "",
            "past_yn": "1",
            "init_gbn": "N",
            "searchGbnRoad": "1",
            "searchGbnBunji": "1",
            "searchGbnBunjiYear": "",
        }

        try:
            data = await self._get_json("searchApt.search", params)
            items = self._extract_list(data)

            if not items:
                return "1"  # 단일 동 건물

            # dong 파라미터가 없으면 첫 번째 동 사용
            if not dong:
                return str(items[0].get("code", "1"))

            # dong과 일치하는 항목 찾기
            for item in items:
                name = item.get("name", "")
                if dong in name or name in dong:
                    return str(item.get("code", "1"))

            # 매칭 실패 시 첫 번째 동
            return str(items[0].get("code", "1"))

        except httpx.HTTPError:
            return "1"

    async def _match_ho_code(
        self,
        apt_code: str,
        dong_code: str,
        notice_date: str,
        ho: str | None,
        address,
    ) -> str | None:
        """호 코드를 매칭한다.

        Input:
            apt_code: 아파트 코드
            dong_code: 동 코드
            notice_date: 공시기준일
            ho: 사용자 입력 호 (예: "302", "101호")
            address: ResolvedAddress

        Output:
            str | None: ho_code 또는 None (매칭 실패)
        """
        bjdong_code = address.bjdong_code or ""
        reg = bjdong_code[:5] if len(bjdong_code) >= 5 else ""
        eub = bjdong_code[5:10] if len(bjdong_code) >= 10 else ""

        current_year = datetime.now(UTC).year

        params = {
            "gbn": "1",
            "year": str(current_year),
            "notice_date": notice_date,
            "notice_date_year": "",
            "gbnApt": "HO",
            "road_reg": reg,
            "road": "",
            "initialword": "",
            "build_bun1": "",
            "build_bun2": "",
            "reg": reg,
            "eub": eub,
            "apt_name": "",
            "bun1": address.bonbun or "0",
            "bun2": address.bubun or "0",
            "apt_code": apt_code,
            "dong_code": dong_code,
            "ho_code": "",
            "past_yn": "1",
            "init_gbn": "N",
            "searchGbnRoad": "1",
            "searchGbnBunji": "1",
            "searchGbnBunjiYear": "",
        }

        try:
            data = await self._get_json("searchApt.search", params)
            items = self._extract_list(data)

            if not items:
                logger.info("[REALTYPRICE] 호 목록 없음: apt_code=%s", apt_code)
                return None

            # ho 파라미터가 없으면 첫 번째 호 사용
            if not ho:
                return str(items[0].get("code"))

            # 숫자만 추출하여 비교
            ho_normalized = re.sub(r"[^\d]", "", ho)

            for item in items:
                name = item.get("name", "")
                name_normalized = re.sub(r"[^\d]", "", name)

                # 정확히 일치
                if ho_normalized == name_normalized:
                    return str(item.get("code"))

                # 부분 일치 (302 == 302, 302호 == 302)
                if ho_normalized in name_normalized or name_normalized in ho_normalized:
                    return str(item.get("code"))

            # 매칭 실패
            logger.info(
                "[REALTYPRICE] 호 매칭 실패: ho=%s, 후보=%s",
                ho,
                [item.get("name") for item in items[:5]],
            )
            return None

        except httpx.HTTPError as e:
            logger.warning("[REALTYPRICE] 호 목록 조회 실패: %s", e)
            return None

    async def _fetch_price_with_codes(
        self,
        apt_code: str,
        dong_code: str,
        ho_code: str,
        notice_date: str,
        exclusive_area: float,
        pnu_code: str,
    ) -> PriceResult | None:
        """apt_code, dong_code, ho_code로 공시가격을 조회한다."""
        current_year = datetime.now(UTC).year

        params = {
            "apt_code": apt_code,
            "dong_code": dong_code,
            "ho_code": ho_code,
            "year": str(current_year),
            "notice_date": notice_date,
            "gbn": "0",
            "page_no": "1",
            "tabGbn": "Text",
        }

        data = await self._get_json("townPriceListPastYearMap.search", params)
        items = self._extract_list(data)

        # 최신 연도부터 매칭 시도
        price = self._match_apartment_price(items, exclusive_area, current_year)
        if price is None:
            price = self._match_apartment_price(
                items, exclusive_area, current_year - 1
            )

        if price is None:
            logger.info(
                "[REALTYPRICE] 공동주택 공시가격 결과 없음: apt_code=%s",
                apt_code,
            )
            return None

        return PriceResult(
            source=self.source_name,
            price=price,
            price_type="공동주택공시가격",
            raw_data={
                "pnu": pnu_code,
                "apt_code": apt_code,
                "dong_code": dong_code,
                "ho_code": ho_code,
                "year": current_year,
            },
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
            - year는 빈값, from_year/to_year로 연도 범위 지정.
        """
        pnu = self._parse_pnu(query.address.pnu_code)
        current_year = datetime.now(UTC).year

        params = {
            "reg": pnu["reg"],
            "eub": pnu["eub"],
            "san": pnu["san"],
            "bun1": pnu["bun1"],
            "bun2": pnu["bun2"],
            "year": "",  # 빈 값 필수
            "from_year": "2005",
            "to_year": str(current_year),
            "gbn": "1",
            "road_code": "",
            "p_initialword": "",
            "build_bun1": "",
            "build_bun2": "",
            "dong_gbn": "",
            "page_no": "1",
            "tabGbn": "Text",
        }

        data = await self._get_json("hpiSearchListApi.search", params)
        items = self._extract_list(data)

        if not items:
            logger.info(
                "[REALTYPRICE] 개별단독주택 공시가격 없음: PNU=%s",
                query.address.pnu_code,
            )
            return None

        # 최신 데이터 (첫 번째 항목)
        item = items[0]
        # API 응답 필드: hprice_w (원 단위 문자열)
        price = self._parse_price_value(item.get("hprice_w") or item.get("hprice", ""))
        if price is None:
            return None

        return PriceResult(
            source=self.source_name,
            price=price,
            price_type="개별단독주택공시가격",
            raw_data={"pnu": query.address.pnu_code, "year": current_year},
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
