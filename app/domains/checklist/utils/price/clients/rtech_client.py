"""부동산테크(R-Tech) 시세 조회 클라이언트.

한국부동산원의 부동산테크(R-Tech) 시스템에서 시세를 조회한다.
아파트·오피스텔·노인복지주택(그룹 A) 시세의 1순위 대안 소스로 사용되며,
안심전세 앱 참고시세의 3순위 소스로도 활용된다.

API 흐름:
1. 세션 획득: GET /land/landMap.do
2. 아파트 리스트: POST /Addr/getAptList.do (reg_code, eub_code)
3. 시세 조회: POST /land/getAreaPriceList.do (aptSeq, ...)

필요 주소키: 법정동코드 (bjdong_code) + 건물명 (building_name)
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx

from app.domains.checklist.utils.price.address import ResolvedAddress
from app.domains.checklist.utils.price.clients import ClientFactory
from app.domains.checklist.utils.price.clients.base_client import BaseClient
from app.domains.checklist.utils.price.enums import HousingType, PriceSource
from app.domains.checklist.utils.price.exceptions import DataParsingError
from app.domains.checklist.utils.price.schemas import EnrichedPriceQuery, PriceResult

logger = logging.getLogger("price.client.rtech")

# ────────────────────────────────────────────
# R-Tech API 상수
# ────────────────────────────────────────────

RTECH_BASE_URL = "https://www.rtech.or.kr"

# 시세 조회 파라미터 상수
TRADE_TYPE_PRICE = "1"  # 시세(1), 실거래(2), 매물(3), 분양(4), 입주(5)
TRADE_CODE_SALE = "1"  # 매매(1), 전세(2)
TRADE_CODE_JEONSE = "2"
AREA_CODE_ALL = "0"  # 전체 면적
AREA_FLAG_DEFAULT = "10000000"

# 카테고리 코드 (artPart)
CATEGORY_APARTMENT = "1"  # 아파트
CATEGORY_OFFICETEL = "4"  # 오피스텔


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
        """R-Tech 세션을 초기화한다."""
        if self._session_initialized:
            return

        try:
            await self.http_client.get(
                f"{self.BASE_URL}/land/landMap.do",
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
        """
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
            return resp.json()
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
        category: str = CATEGORY_APARTMENT,
        trade_code: str = TRADE_CODE_SALE,
    ) -> dict | None:
        """아파트 시세를 조회한다."""
        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/land/getAreaPriceList.do",
                data={
                    "aptSeq": str(apt_seq),
                    "tradeType": TRADE_TYPE_PRICE,
                    "artPart": category,
                    "tradeCode": trade_code,
                    "areaCode": AREA_CODE_ALL,
                    "areaFlag": AREA_FLAG_DEFAULT,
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

        # OUT_PRICE는 만원 단위
        try:
            raw_price = best_match.get("OUT_PRICE", 0)
            price = int(raw_price) * 10_000
        except (ValueError, TypeError) as e:
            raise DataParsingError("rtech", f"가격 파싱 실패: {raw_price}") from e

        return {
            "price": price,
            "raw": {
                "apt_seq": apt_seq,
                "pyong": best_match.get("PYONG"),
                "priv_area": best_match.get("PRIV_AREA"),
                "out_price": raw_price,
                "upper_price": best_match.get("UPPER_PRICE"),
            },
        }

    @staticmethod
    def _find_closest_area(price_list: list[dict], target_area: float) -> dict | None:
        """전용면적이 가장 근접한 항목을 반환한다."""
        best: dict | None = None
        min_diff = float("inf")

        for item in price_list:
            # PYONG 필드가 전용면적 (㎡)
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
            return CATEGORY_OFFICETEL
        return CATEGORY_APARTMENT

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
            trade_code=TRADE_CODE_JEONSE,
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
