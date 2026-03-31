"""부동산테크(R-Tech) 시세 조회 클라이언트.

한국부동산원의 부동산테크(R-Tech) 시스템에서 시세를 조회한다.
아파트·오피스텔·노인복지주택(그룹 A) 시세의 1순위 대안 소스로 사용되며,
안심전세 앱 참고시세의 3순위 소스로도 활용된다.

API 흐름:
1. 세션 획득: GET /land/landMap.do
2. 아파트 리스트: POST /Addr/getAptList.do (reg_code, eub_code)
3. 시세 조회: POST /land/getAreaPriceList.do (aptSeq, ...) → pyongSeq 획득
4. 하한/상한가 조회: POST /maktPrc/getMarketPriceAptAreaChangeList.do (aptSeq, pyongSeq)

필요 주소키: 법정동코드 (bjdong_code) + 건물명 (building_name)
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx

from app.domains.price.address import ResolvedAddress
from app.domains.price.clients import ClientFactory
from app.domains.price.clients.base_client import BaseClient
from app.domains.price.constants import (
    RTECH_AREA_CODE_ALL,
    RTECH_AREA_FLAG_DEFAULT,
    RTECH_BASE_URL,
    RTECH_CATEGORY_APARTMENT,
    RTECH_CATEGORY_OFFICETEL,
    RTECH_DEFAULT_HEADERS,
    RTECH_TRADE_CODE_JEONSE,
    RTECH_TRADE_CODE_SALE,
    RTECH_TRADE_TYPE_PRICE,
)
from app.domains.price.enums import HousingType, PriceSource
from app.domains.price.exceptions import DataParsingError
from app.domains.price.schemas import EnrichedPriceQuery, PriceResult

logger = logging.getLogger("price.client.rtech")


@ClientFactory.register(PriceSource.RTECH)
class RtechClient(BaseClient):
    """부동산테크(R-Tech) 시세 조회.

    - 법정동코드 기반 아파트 검색
    - 건물명 매칭으로 단지 특정
    - 반환: 부동산원 시세 (매매 기준)
    """

    BASE_URL = RTECH_BASE_URL

    def __init__(self, http_client: httpx.AsyncClient) -> None:
        super().__init__(http_client)
        self._session_initialized = False

    @property
    def source_name(self) -> str:
        return "rtech"

    @property
    def source(self) -> PriceSource:
        return PriceSource.RTECH

    @property
    def base_url(self) -> str:
        return self.BASE_URL

    @property
    def is_crawling(self) -> bool:
        # 실제로는 내부 API 사용하지만, 세션 기반이므로 크롤링이라고 하겠음.
        return True

    def _extract_address_key(self, address: ResolvedAddress) -> dict:
        """주소에서 R-Tech API 호출에 필요한 키를 추출한다."""
        bjdong_code = address.bjdong_code or ""
        return {
            "reg_code": bjdong_code[:5] if len(bjdong_code) >= 5 else "",
            "eub_code": bjdong_code[5:10] if len(bjdong_code) >= 10 else "",
            "building_name": address.building_name or "",
            "bjdong": address.bjdong or "",
        }

    async def _ensure_session(self) -> None:
        """R-Tech 세션을 초기화한다.
        
        R-Tech API는 세션 쿠키가 필요하며, 첫 요청 직후에는
        세션이 아직 안정화되지 않을 수 있어 약간의 지연이 필요하다.
        """
        if self._session_initialized:
            return

        try:
            # 세션 초기화 요청
            resp = await self.http_client.get(
                f"{self.BASE_URL}/land/landMap.do",
                timeout=self.timeout,
            )
            resp.raise_for_status()
            
            # 세션 안정화를 위한 추가 요청 (메인 페이지)
            # R-Tech는 세션 쿠키 설정 후 첫 번째 API 요청이 실패할 수 있음
            await self.http_client.get(
                f"{self.BASE_URL}/Main.do",
                timeout=self.timeout,
            )
            
            self._session_initialized = True
            logger.debug("[RTECH] 세션 초기화 완료")
        except httpx.HTTPError as e:
            logger.warning("[RTECH] 세션 초기화 실패: %s", e)

    async def _do_fetch(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """부동산테크 시세를 조회한다.

        1. 세션 초기화
        2. 법정동코드로 아파트 리스트 조회
        3. 건물명으로 단지 매칭
        4. 시세 조회 (전용면적 기준)
        
        Note: R-Tech API는 세션이 안정화되기 전 첫 요청이 실패할 수 있어
        실패 시 세션을 리셋하고 한 번 재시도한다.
        """
        max_attempts = 2
        
        for attempt in range(1, max_attempts + 1):
            logger.debug("[RTECH] 시세 조회 시도 %d/%d", attempt, max_attempts)
            result = await self._do_fetch_once(query)
            if result is not None:
                logger.debug("[RTECH] 시세 조회 성공 (attempt=%d)", attempt)
                return result
            
            # 첫 번째 시도 실패 시 세션 리셋 후 재시도
            if attempt < max_attempts:
                logger.debug("[RTECH] 첫 시도 실패, 세션 리셋 후 재시도")
                self._session_initialized = False
        
        logger.debug("[RTECH] 모든 시도 실패")
        return None
    
    async def _do_fetch_once(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """R-Tech 시세 조회 (단일 시도)."""
        await self._ensure_session()

        addr_key = self._extract_address_key(query.address)
        if not addr_key["reg_code"] or not addr_key["eub_code"]:
            logger.info("[RTECH] 법정동코드 누락: %s", query.address.bjdong_code)
            return None

        # Step 1: 아파트 리스트 조회
        apt_list = await self._get_apt_list(addr_key["reg_code"], addr_key["eub_code"])
        if not apt_list:
            logger.info(
                "[RTECH] 아파트 리스트 없음: reg=%s, eub=%s",
                addr_key["reg_code"],
                addr_key["eub_code"],
            )
            return None

        # Step 2: 건물명으로 단지 매칭
        apt_info = self._find_apt_by_name(apt_list, addr_key["building_name"])
        if not apt_info:
            logger.info(
                "[RTECH] 건물명 매칭 실패: %s (후보: %d개)",
                addr_key["building_name"],
                len(apt_list),
            )
            return None

        # Step 3: 시세 조회
        category = self._get_category_code(query.housing_type)
        price_info = await self._get_price(
            apt_seq=apt_info["SEQ"],
            exclusive_area=query.exclusive_area,
            category=category,
        )

        # 오피스텔인데 시세가 없으면 아파트 카테고리로 fallback 조회
        # (R-Tech에서 오피스텔이 아파트로 등록된 경우가 있음)
        if not price_info and query.housing_type == HousingType.OFFICETEL:
            logger.debug(
                "[RTECH] 오피스텔 시세 없음, 아파트 카테고리로 fallback: aptSeq=%s",
                apt_info["SEQ"],
            )
            price_info = await self._get_price(
                apt_seq=apt_info["SEQ"],
                exclusive_area=query.exclusive_area,
                category=RTECH_CATEGORY_APARTMENT,
            )

        if not price_info:
            return None

        return PriceResult(
            source=self.source_name,
            price=price_info["price"],
            price_type="부동산원시세",
            raw_data=price_info.get("raw", {}),
            retrieved_at=datetime.now(UTC),
        )

    async def _get_apt_list(self, reg_code: str, eub_code: str) -> list[dict]:
        """동 코드로 아파트 리스트를 조회한다."""
        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/Addr/getAptList.do",
                data={"reg_code": reg_code, "eub_code": eub_code},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            logger.debug(
                "[RTECH] 아파트 리스트 조회: reg=%s, eub=%s, 결과=%d건",
                reg_code,
                eub_code,
                len(data) if isinstance(data, list) else 0,
            )
            return data if isinstance(data, list) else []
        except httpx.HTTPError as e:
            logger.warning("[RTECH] 아파트 리스트 조회 실패: %s", e)
            return []

    def _find_apt_by_name(
        self, apt_list: list[dict], building_name: str
    ) -> dict | None:
        """건물명으로 아파트를 찾는다."""
        if not building_name:
            # 건물명 없으면 첫 번째 반환 (또는 None)
            return apt_list[0] if apt_list else None

        # 정확히 일치
        for apt in apt_list:
            apt_name = apt.get("APT_NAME", "")
            if apt_name == building_name:
                return apt

        # 부분 일치 (건물명이 아파트명에 포함)
        for apt in apt_list:
            apt_name = apt.get("APT_NAME", "")
            if building_name in apt_name or apt_name in building_name:
                return apt

        # 공백 제거 후 부분 일치
        normalized_name = building_name.replace(" ", "")
        for apt in apt_list:
            apt_name = apt.get("APT_NAME", "").replace(" ", "")
            if normalized_name in apt_name or apt_name in normalized_name:
                return apt

        return None

    async def _get_price(
        self,
        apt_seq: int | str,
        exclusive_area: float,
        category: str = RTECH_CATEGORY_APARTMENT,
        trade_code: str = RTECH_TRADE_CODE_SALE,
    ) -> dict | None:
        """아파트 시세를 조회한다 (하한가/상한가 포함)."""
        # Step 1: 면적별 시세 리스트 조회 → pyongSeq 획득
        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/land/getAreaPriceList.do",
                data={
                    "aptSeq": str(apt_seq),
                    "tradeType": RTECH_TRADE_TYPE_PRICE,
                    "artPart": category,
                    "tradeCode": trade_code,
                    "areaCode": RTECH_AREA_CODE_ALL,
                    "areaFlag": RTECH_AREA_FLAG_DEFAULT,
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            price_list = resp.json()
        except httpx.HTTPError as e:
            logger.warning("[RTECH] 시세 조회 실패: %s", e)
            return None

        if not price_list:
            logger.info("[RTECH] 시세 데이터 없음: aptSeq=%s", apt_seq)
            return None

        # 전용면적 가장 근접한 항목 선택
        best_match = self._find_closest_area(price_list, exclusive_area)
        if not best_match:
            return None

        pyong_seq = best_match.get("PYONG_SEQ")

        # Step 2: 하한가/상한가 조회 (maktPrc API)
        lower_price = None
        upper_price = None
        amt_dt = None
        if pyong_seq:
            price_range = await self._get_price_range(
                apt_seq=apt_seq,
                pyong_seq=pyong_seq,
                category=category,
                trade_code=trade_code,
            )
            if price_range:
                lower_price = price_range.get("lower_price")
                upper_price = price_range.get("upper_price")
                amt_dt = price_range.get("amt_dt")

        # 하한가 기준으로 price 설정 (없으면 OUT_PRICE 사용)
        try:
            if lower_price is not None:
                price = int(lower_price) * 10_000
            else:
                raw_price = best_match.get("OUT_PRICE", 0)
                price = int(raw_price) * 10_000
        except (ValueError, TypeError) as e:
            raise DataParsingError("rtech", "가격 파싱 실패") from e

        return {
            "price": price,
            "raw": {
                "apt_seq": apt_seq,
                "pyong_seq": pyong_seq,
                "exclusive_area": best_match.get("PYONG"),  # 전용면적 (㎡)
                "pyong": best_match.get("PRIV_AREA"),  # 평수
                "lower_price": lower_price,
                "upper_price": upper_price,
                "out_price": best_match.get("OUT_PRICE"),
                "amt_dt": amt_dt,  # 시세기준일
            },
        }

    async def _get_price_range(
        self,
        apt_seq: int | str,
        pyong_seq: int | str,
        category: str = RTECH_CATEGORY_APARTMENT,
        trade_code: str = RTECH_TRADE_CODE_SALE,
    ) -> dict | None:
        """하한가/상한가를 조회한다 (maktPrc API).

        시세는 매주 월요일 기준으로 해당 주 금요일에 공표된다.
        따라서 가장 최근 금요일(공표일)을 기준으로 조회한다.
        """
        from datetime import timedelta

        today = datetime.now()
        weekday = today.weekday()  # 월=0, 화=1, 수=2, 목=3, 금=4, 토=5, 일=6

        # 가장 최근 금요일 계산
        if weekday >= 4:  # 금, 토, 일
            days_since_friday = weekday - 4
        else:  # 월, 화, 수, 목
            days_since_friday = weekday + 3

        last_friday = today - timedelta(days=days_since_friday)
        fn_date = last_friday.strftime("%Y-%m-%d")
        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/maktPrc/getMarketPriceAptAreaChangeList.do",
                data={
                    "aptSeq": str(apt_seq),
                    "pyongSeq": str(pyong_seq),
                    "categoryCd": category,
                    "fnDateToOpenDt": fn_date,
                    "periodYear": "1",
                    "viewAreaType": "PRIV",
                },
                headers=RTECH_DEFAULT_HEADERS,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            result = resp.json()
        except httpx.HTTPError as e:
            logger.warning("[RTECH] 하한/상한가 조회 실패: %s", e)
            return None

        if not result or not isinstance(result, list):
            return None

        # AMT_DT 기준으로 정렬해서 가장 최신 데이터 사용
        sorted_result = sorted(result, key=lambda x: x.get("AMT_DT", ""), reverse=True)
        latest = sorted_result[0]

        # S = Sale(매매), R = Rent(전세)
        if trade_code == RTECH_TRADE_CODE_SALE:
            lower_price = latest.get("S_LOWER_PRICE")
            upper_price = latest.get("S_UPPER_PRICE")
        else:
            lower_price = latest.get("R_LOWER_PRICE")
            upper_price = latest.get("R_UPPER_PRICE")

        return {
            "lower_price": lower_price,
            "upper_price": upper_price,
            "amt_dt": latest.get("AMT_DT"),
        }

    @staticmethod
    def _find_closest_area(price_list: list[dict], target_area: float) -> dict | None:
        """전용면적이 가장 근접한 항목을 반환한다."""
        best: dict | None = None
        min_diff = float("inf")

        for item in price_list:
            # PYONG이 전용면적 (㎡), PRIV_AREA는 평수
            area = item.get("PYONG")
            if area is None:
                continue
            try:
                diff = abs(float(area) - target_area)
            except (ValueError, TypeError):
                continue
            if diff < min_diff:
                min_diff = diff
                best = item

        return best

    @staticmethod
    def _get_category_code(housing_type: HousingType | None) -> str:
        """주택유형에 따른 카테고리 코드를 반환한다."""
        if housing_type == HousingType.OFFICETEL:
            return RTECH_CATEGORY_OFFICETEL
        return RTECH_CATEGORY_APARTMENT

    async def health_check(self) -> bool:
        """부동산테크 API 가용성 확인."""
        try:
            resp = await self.http_client.get(
                f"{self.BASE_URL}/land/landMap.do",
                timeout=self.timeout,
            )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    # ────────────────────────────────────────────
    # 전세 시세 조회 (확장)
    # ────────────────────────────────────────────

    async def fetch_jeonse_price(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """전세 시세를 조회한다."""
        await self._ensure_session()

        addr_key = self._extract_address_key(query.address)
        if not addr_key["reg_code"] or not addr_key["eub_code"]:
            return None

        apt_list = await self._get_apt_list(addr_key["reg_code"], addr_key["eub_code"])
        if not apt_list:
            return None

        apt_info = self._find_apt_by_name(apt_list, addr_key["building_name"])
        if not apt_info:
            return None

        category = self._get_category_code(query.housing_type)
        price_info = await self._get_price(
            apt_seq=apt_info["SEQ"],
            exclusive_area=query.exclusive_area,
            category=category,
            trade_code=RTECH_TRADE_CODE_JEONSE,
        )
        if not price_info:
            return None

        return PriceResult(
            source=self.source_name,
            price=price_info["price"],
            price_type="부동산원전세시세",
            raw_data=price_info.get("raw", {}),
            retrieved_at=datetime.now(UTC),
        )

    async def fetch_price_average(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """산술평균 시세를 조회한다.

        (상한가 + 하한가) / 2 를 반환한다.
        최저층(1~2층)이 아닌 경우에 적용된다.

        Args:
            query: 시세 조회 쿼리

        Returns:
            PriceResult (price = 산술평균) 또는 None
        """
        await self._ensure_session()

        addr_key = self._extract_address_key(query.address)
        if not addr_key["reg_code"] or not addr_key["eub_code"]:
            logger.info("[RTECH] 법정동코드 누락: %s", query.address.bjdong_code)
            return None

        apt_list = await self._get_apt_list(addr_key["reg_code"], addr_key["eub_code"])
        if not apt_list:
            logger.info(
                "[RTECH] 아파트 리스트 없음: reg=%s, eub=%s",
                addr_key["reg_code"],
                addr_key["eub_code"],
            )
            return None

        apt_info = self._find_apt_by_name(apt_list, addr_key["building_name"])
        if not apt_info:
            logger.info(
                "[RTECH] 건물명 매칭 실패: %s (후보: %d개)",
                addr_key["building_name"],
                len(apt_list),
            )
            return None

        category = self._get_category_code(query.housing_type)
        price_info = await self._get_price_with_average(
            apt_seq=apt_info["SEQ"],
            exclusive_area=query.exclusive_area,
            category=category,
        )

        # 오피스텔인데 시세가 없으면 아파트 카테고리로 fallback 조회
        if not price_info and query.housing_type == HousingType.OFFICETEL:
            logger.debug(
                "[RTECH] 오피스텔 산술평균 시세 없음, 아파트 카테고리로 fallback: aptSeq=%s",
                apt_info["SEQ"],
            )
            price_info = await self._get_price_with_average(
                apt_seq=apt_info["SEQ"],
                exclusive_area=query.exclusive_area,
                category=RTECH_CATEGORY_APARTMENT,
            )

        if not price_info:
            return None

        return PriceResult(
            source=self.source_name,
            price=price_info["price"],
            price_type="부동산원시세_산술평균",
            raw_data=price_info.get("raw", {}),
            retrieved_at=datetime.now(UTC),
        )

    async def _get_price_with_average(
        self,
        apt_seq: int | str,
        exclusive_area: float,
        category: str = RTECH_CATEGORY_APARTMENT,
        trade_code: str = RTECH_TRADE_CODE_SALE,
    ) -> dict | None:
        """아파트 시세를 조회하고 산술평균(상한가+하한가)/2를 반환한다."""
        # Step 1: 면적별 시세 리스트 조회 → pyongSeq 획득
        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/land/getAreaPriceList.do",
                data={
                    "aptSeq": str(apt_seq),
                    "tradeType": RTECH_TRADE_TYPE_PRICE,
                    "artPart": category,
                    "tradeCode": trade_code,
                    "areaCode": RTECH_AREA_CODE_ALL,
                    "areaFlag": RTECH_AREA_FLAG_DEFAULT,
                },
                timeout=self.timeout,
            )
            resp.raise_for_status()
            price_list = resp.json()
        except httpx.HTTPError as e:
            logger.warning("[RTECH] 시세 조회 실패: %s", e)
            return None

        if not price_list:
            logger.info("[RTECH] 시세 데이터 없음: aptSeq=%s", apt_seq)
            return None

        # 전용면적 가장 근접한 항목 선택
        best_match = self._find_closest_area(price_list, exclusive_area)
        if not best_match:
            return None

        pyong_seq = best_match.get("PYONG_SEQ")

        # Step 2: 하한가/상한가 조회 (maktPrc API)
        lower_price = None
        upper_price = None
        amt_dt = None
        if pyong_seq:
            price_range = await self._get_price_range(
                apt_seq=apt_seq,
                pyong_seq=pyong_seq,
                category=category,
                trade_code=trade_code,
            )
            if price_range:
                lower_price = price_range.get("lower_price")
                upper_price = price_range.get("upper_price")
                amt_dt = price_range.get("amt_dt")

        # 산술평균 계산: (상한가 + 하한가) / 2
        average_price_raw = None
        price_source = None
        
        try:
            if lower_price is not None and upper_price is not None:
                average_price_raw = (float(lower_price) + float(upper_price)) / 2
                price = int(average_price_raw * 10_000)
                price_source = "average"
                logger.debug(
                    "[RTECH] 산술평균: lower=%s, upper=%s, avg=%.2f, price=%d",
                    lower_price,
                    upper_price,
                    average_price_raw,
                    price,
                )
            elif lower_price is not None:
                # 상한가 없으면 하한가만 사용
                price = int(float(lower_price) * 10_000)
                price_source = "lower_only"
                logger.debug("[RTECH] 상한가 없음, 하한가 사용: %s", lower_price)
            else:
                # 하한가도 없으면 OUT_PRICE 사용
                raw_price = best_match.get("OUT_PRICE", 0)
                price = int(raw_price) * 10_000
                price_source = "out_price"
                logger.debug("[RTECH] 시세범위 없음, OUT_PRICE 사용: %s", raw_price)
        except (ValueError, TypeError) as e:
            raise DataParsingError("rtech", "가격 파싱 실패") from e

        return {
            "price": price,
            "raw": {
                "apt_seq": apt_seq,
                "pyong_seq": pyong_seq,
                "exclusive_area": best_match.get("PYONG"),
                "pyong": best_match.get("PRIV_AREA"),
                "lower_price": lower_price,
                "upper_price": upper_price,
                "average_price": average_price_raw,
                "out_price": best_match.get("OUT_PRICE"),
                "amt_dt": amt_dt,
                "price_type": "average",
                "price_source": price_source,
            },
        }
