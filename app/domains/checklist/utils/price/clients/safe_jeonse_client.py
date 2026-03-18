"""안심전세 소규모단지 시세 조회 클라이언트.

한국부동산원의 부동산테크(R-Tech) 시스템에서 소규모단지(빌라, 연립 등) 시세를 조회한다.
아파트가 아닌 소규모 주택의 시세 조회에 사용되며, 안심전세 앱 참고시세의 소스로 활용된다.

API 흐름:
    1. 세션 획득: GET /land/landMap.do
    2. 좌표 기반 검색: POST /land/getSmallHouseList.do (x1, y1, x2, y2 bounding box)
       - 또는 키워드 검색: POST /land/findKeywordBySmallHouse.do (keyword)
    3. 시세 조회: POST /smallComplex/getMpPriceAreaList.do (aptSeq)

필요 주소키: 좌표 (lat, lng) 또는 법정동코드 (bjdong_code) + 건물명 (building_name)
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx
from pyproj import Transformer

from app.domains.checklist.utils.price.address import ResolvedAddress
from app.domains.checklist.utils.price.clients import ClientFactory
from app.domains.checklist.utils.price.clients.base_client import BaseClient
from app.domains.checklist.utils.price.constants import (
    RTECH_BASE_URL,
    RTECH_DEFAULT_HEADERS,
)
from app.domains.checklist.utils.price.enums import PriceSource
from app.domains.checklist.utils.price.exceptions import DataParsingError
from app.domains.checklist.utils.price.schemas import EnrichedPriceQuery, PriceResult

logger = logging.getLogger("price.client.safe_jeonse")

# 하위 호환성을 위한 별칭
DEFAULT_HEADERS = RTECH_DEFAULT_HEADERS

# 좌표 변환기: R-Tech API는 EPSG:5181 (Korea 2000 / Central Belt) 좌표계 사용
_transformer_wgs84_to_5181 = Transformer.from_crs(
    "EPSG:4326", "EPSG:5181", always_xy=True
)
# JusoClient는 EPSG:5179 (Korea 2000 / Unified CS, UTM-K) 좌표를 반환
_transformer_5179_to_5181 = Transformer.from_crs(
    "EPSG:5179", "EPSG:5181", always_xy=True
)


def is_wgs84_coord(lat: float, lng: float) -> bool:
    """좌표가 WGS84 범위인지 확인한다.

    Input:
        lat (float): 위도 값
        lng (float): 경도 값

    Output:
        bool: WGS84 좌표 범위(한국: 위도 33~43, 경도 124~132) 내이면 True
    """
    return 33 < lat < 43 and 124 < lng < 132


def convert_to_tm(lat: float, lng: float) -> tuple[float, float]:
    """좌표를 EPSG:5181 TM 좌표로 변환한다.

    Input:
        lat (float): 위도 또는 Y 좌표
        lng (float): 경도 또는 X 좌표

    Output:
        tuple[float, float]: (x, y) TM 좌표 튜플 (EPSG:5181)

    Description:
        - 입력 좌표가 WGS84인지 UTM-K(EPSG:5179)인지 자동 감지하여 변환한다.
        - WGS84 범위(한국): 위도 33~43, 경도 124~132
    """
    if is_wgs84_coord(lat, lng):
        x, y = _transformer_wgs84_to_5181.transform(lng, lat)
    else:
        # EPSG:5179 (UTM-K) → EPSG:5181, JusoClient 반환값: lat=Y, lng=X
        x, y = _transformer_5179_to_5181.transform(lng, lat)
    return x, y


def wgs84_to_tm(lat: float, lng: float) -> tuple[float, float]:
    """WGS84 좌표를 TM 좌표(EPSG:5181)로 변환한다.

    Input:
        lat (float): 위도 (WGS84)
        lng (float): 경도 (WGS84)

    Output:
        tuple[float, float]: (x, y) TM 좌표 튜플 (EPSG:5181)
    """
    x, y = _transformer_wgs84_to_5181.transform(lng, lat)
    return x, y


@ClientFactory.register(PriceSource.SAFE_JEONSE)
class SafeJeonseClient(BaseClient):
    """안심전세 소규모단지 시세 조회 클라이언트.

    Description:
        - 법정동코드 또는 키워드 기반 소규모단지 검색
        - 건물명 매칭으로 단지 특정
        - 반환: 부동산원 시세 (매매/전세 기준)
    """

    BASE_URL = RTECH_BASE_URL

    def __init__(self, http_client: httpx.AsyncClient) -> None:
        """SafeJeonseClient 초기화.

        Input:
            http_client (httpx.AsyncClient): HTTP 클라이언트 인스턴스
        """
        super().__init__(http_client)
        self._session_initialized = False

    @property
    def source_name(self) -> str:
        """데이터 소스 이름을 반환한다."""
        return "safe_jeonse"

    @property
    def source(self) -> PriceSource:
        """PriceSource enum 값을 반환한다."""
        return PriceSource.SAFE_JEONSE

    @property
    def base_url(self) -> str:
        """API 기본 URL을 반환한다."""
        return self.BASE_URL

    @property
    def is_crawling(self) -> bool:
        """크롤링 방식 여부를 반환한다."""
        return True

    def _extract_address_key(self, address: ResolvedAddress) -> dict:
        """주소에서 API 호출에 필요한 키를 추출한다.

        Input:
            address (ResolvedAddress): 해석된 주소 객체

        Output:
            dict: API 호출에 필요한 키 딕셔너리
                - addr_code, reg_code, eub_code, building_name, bjdong, lat, lng
        """
        bjdong_code = address.bjdong_code or ""
        return {
            "addr_code": bjdong_code[:10] if len(bjdong_code) >= 10 else bjdong_code,
            "reg_code": bjdong_code[:5] if len(bjdong_code) >= 5 else "",
            "eub_code": bjdong_code[5:10] if len(bjdong_code) >= 10 else "",
            "building_name": address.building_name or "",
            "bjdong": address.bjdong or "",
            "lat": getattr(address, "lat", None),
            "lng": getattr(address, "lng", None),
        }

    async def _ensure_session(self) -> None:
        """R-Tech 세션을 초기화한다.

        Description:
            - landMap.do 호출로 세션 쿠키를 획득한다.
            - 이미 초기화된 경우 스킵한다.
        """
        if self._session_initialized:
            return

        try:
            await self.http_client.get(
                f"{self.BASE_URL}/land/landMap.do",
                timeout=self.timeout,
            )
            self._session_initialized = True
            logger.debug("[SAFE_JEONSE] 세션 초기화 완료")
        except httpx.HTTPError as e:
            logger.warning("[SAFE_JEONSE] 세션 초기화 실패: %s", e)

    async def _do_fetch(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """소규모단지 시세를 조회한다.

        Input:
            query (EnrichedPriceQuery): 시세 조회 쿼리 (주소, 전용면적 등 포함)

        Output:
            PriceResult | None: 시세 조회 결과, 실패 시 None

        Description:
            1. 세션 초기화
            2. 좌표 기반으로 소규모단지 목록 조회 (우선)
               - 좌표가 없으면 키워드 검색 → 검색 결과의 좌표로 목록 조회
            3. 건물명으로 단지 매칭
            4. 시세 조회 (전용면적 기준)
        """
        await self._ensure_session()

        addr_key = self._extract_address_key(query.address)
        lat = addr_key.get("lat")
        lng = addr_key.get("lng")
        building_name = addr_key.get("building_name", "")
        bjdong = addr_key.get("bjdong", "")

        # Step 1: 소규모단지 목록 확보 (좌표 우선)
        house_list = await self._resolve_house_list(
            lat=lat,
            lng=lng,
            building_name=building_name,
            bjdong=bjdong,
        )

        if not house_list:
            logger.info(
                "[SAFE_JEONSE] 소규모단지 목록 없음: lat=%s, lng=%s, building=%s",
                lat,
                lng,
                building_name,
            )
            return None

        # Step 2: 건물명으로 단지 매칭
        house_info = self._find_house_by_name(house_list, addr_key["building_name"])
        if not house_info:
            logger.info(
                "[SAFE_JEONSE] 건물명 매칭 실패: %s (후보: %d개)",
                addr_key["building_name"],
                len(house_list),
            )
            return None

        # Step 3: 시세 조회
        apt_seq = (
            house_info.get("APT_SEQ")
            or house_info.get("aptSeq")
            or house_info.get("SEQ")
        )
        if not apt_seq:
            logger.info("[SAFE_JEONSE] aptSeq 누락: %s", house_info)
            return None

        price_info = await self._get_price(
            apt_seq=apt_seq,
            exclusive_area=query.exclusive_area,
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

    async def _resolve_house_list(
        self,
        *,
        lat: float | None,
        lng: float | None,
        building_name: str,
        bjdong: str,
    ) -> list[dict]:
        """좌표 우선 + 키워드 폴백으로 소규모 주택 목록을 확보한다.

        Input:
            lat (float | None): 위도
            lng (float | None): 경도
            building_name (str): 건물명
            bjdong (str): 법정동명

        Output:
            list[dict]: 소규모 주택 목록

        Description:
            1. 좌표가 있으면 좌표 기반 조회
            2. 좌표가 없으면 키워드 검색 후 검색 결과의 좌표로 조회
            3. 건물명, 법정동 등 다양한 키워드로 시도
        """
        # 좌표가 있으면 좌표 기반 조회
        if lat and lng:
            by_coord = await self._get_small_house_list_by_coord(lat, lng)
            if by_coord:
                logger.info(
                    "[SAFE_JEONSE] 좌표 기반 조회 성공: lat=%s, lng=%s, count=%d",
                    lat,
                    lng,
                    len(by_coord),
                )
                return by_coord

        # 키워드 검색 → 검색 결과의 좌표로 조회
        keywords = [k for k in [building_name, bjdong] if k]
        for keyword in keywords:
            area_list = await self._search_small_house(keyword)
            for area in area_list[:3]:
                x = area.get("X")
                y = area.get("Y")
                if not x or not y:
                    continue
                by_keyword = await self._get_small_house_list_by_tm(float(x), float(y))
                if by_keyword:
                    logger.info(
                        "[SAFE_JEONSE] 키워드 기반 조회 성공: keyword=%s, count=%d",
                        keyword,
                        len(by_keyword),
                    )
                    return by_keyword

        return []

    async def _search_small_house(self, keyword: str) -> list[dict]:
        """키워드로 소규모단지를 검색한다.

        Input:
            keyword (str): 검색 키워드 (건물명, 법정동명 등)

        Output:
            list[dict]: 검색 결과 목록 (X, Y 좌표 포함)

        Description:
            - 검색 결과에는 X, Y (TM 좌표)가 포함되어 있어
              이후 _get_small_house_list_by_tm으로 목록을 조회할 수 있다.
        """
        if not keyword:
            return []

        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/land/findKeywordBySmallHouse.do",
                data={"keyword": keyword},
                headers=DEFAULT_HEADERS,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            result = resp.json()
            if isinstance(result, list):
                return result
            return []
        except httpx.HTTPError as e:
            logger.warning("[SAFE_JEONSE] 소규모단지 검색 실패: %s", e)
            return []

    async def _get_small_house_list_by_coord(
        self,
        lat: float,
        lng: float,
        radius: float = 500,
    ) -> list[dict]:
        """좌표 기반으로 소규모 주택 목록을 조회한다.

        Input:
            lat (float): 위도 또는 Y 좌표
            lng (float): 경도 또는 X 좌표
            radius (float): 검색 반경 (미터, 기본값 500)

        Output:
            list[dict]: 소규모 주택 목록

        Description:
            - WGS84 또는 UTM-K(EPSG:5179) 좌표를 자동 감지하여
              EPSG:5181 TM 좌표로 변환 후 bounding box 쿼리를 수행한다.
        """
        x, y = convert_to_tm(lat, lng)
        return await self._get_small_house_list_by_tm(x, y, radius)

    async def _get_small_house_list_by_tm(
        self,
        x: float,
        y: float,
        radius: float = 500,
    ) -> list[dict]:
        """TM 좌표 기반으로 소규모 주택 목록을 조회한다.

        Input:
            x (float): TM X 좌표 (EPSG:5181)
            y (float): TM Y 좌표 (EPSG:5181)
            radius (float): 검색 반경 (미터, 기본값 500)

        Output:
            list[dict]: 소규모 주택 목록

        Description:
            - R-Tech API는 bounding box (x1, y1, x2, y2) 파라미터를 요구한다.
        """
        x1 = x - radius
        y1 = y - radius
        x2 = x + radius
        y2 = y + radius

        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/land/getSmallHouseList.do",
                data={"x1": str(x1), "y1": str(y1), "x2": str(x2), "y2": str(y2)},
                headers=DEFAULT_HEADERS,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            result = resp.json()
            if isinstance(result, list):
                logger.debug("[SAFE_JEONSE] 소규모 주택 %d건 조회", len(result))
                return result
            return []
        except httpx.HTTPError as e:
            logger.warning("[SAFE_JEONSE] 소규모 주택 목록 조회 실패: %s", e)
            return []

    async def _get_small_house_list(
        self, addr_code: str, lat: float | None = None, lng: float | None = None
    ) -> list[dict]:
        """법정동코드로 소규모단지 목록을 조회한다 (레거시 지원용).

        Input:
            addr_code (str): 법정동코드 (10자리)
            lat (float | None): 위도 (선택)
            lng (float | None): 경도 (선택)

        Output:
            list[dict]: 소규모단지 목록

        Description:
            - 좌표가 있으면 좌표 기반 조회를 수행한다.
            - 법정동코드만으로는 R-Tech API가 결과를 반환하지 않는다.
        """
        if lat and lng:
            return await self._get_small_house_list_by_coord(lat, lng)

        logger.debug(
            "[SAFE_JEONSE] 법정동코드 기반 조회는 지원되지 않음: addr_code=%s",
            addr_code,
        )
        return []

    def _find_house_by_name(
        self, house_list: list[dict], building_name: str
    ) -> dict | None:
        """건물명으로 소규모단지를 찾는다.

        Input:
            house_list (list[dict]): 소규모단지 목록
            building_name (str): 검색할 건물명

        Output:
            dict | None: 매칭된 단지 정보, 없으면 None

        Description:
            매칭 우선순위:
            1. 정확히 일치
            2. 부분 일치 (건물명이 목록 이름에 포함)
            3. 공백 제거 후 부분 일치
            4. 건물명이 없으면 첫 번째 결과 반환
        """
        if not building_name:
            return house_list[0] if house_list else None

        name_fields = ["APT_NAME", "aptName", "BLDG_NAME", "bldgName", "HO_NAME"]

        # 정확히 일치
        for house in house_list:
            for field in name_fields:
                house_name = house.get(field, "")
                if house_name and house_name == building_name:
                    return house

        # 부분 일치
        for house in house_list:
            for field in name_fields:
                house_name = house.get(field, "")
                if house_name and (
                    building_name in house_name or house_name in building_name
                ):
                    return house

        # 공백 제거 후 부분 일치
        normalized_name = building_name.replace(" ", "")
        for house in house_list:
            for field in name_fields:
                house_name = house.get(field, "").replace(" ", "")
                if house_name and (
                    normalized_name in house_name or house_name in normalized_name
                ):
                    return house

        return None

    async def _get_price(
        self,
        apt_seq: int | str,
        exclusive_area: float,
    ) -> dict | None:
        """소규모단지 시세를 조회한다.

        Input:
            apt_seq (int | str): 단지 식별자 (SEQ)
            exclusive_area (float): 전용면적 (㎡)

        Output:
            dict | None: 시세 정보 {"price": int, "raw": dict}, 실패 시 None

        Exception:
            DataParsingError: 가격 파싱 실패 시 발생

        Description:
            - getMpPriceAreaList.do API로 면적별 시세를 조회한다.
            - 전용면적에 가장 근접한 항목을 선택한다.
            - 하한가(MASTER_LOWER_PRICE)를 기준으로 가격을 반환한다.
        """
        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/smallComplex/getMpPriceAreaList.do",
                data={"aptSeq": str(apt_seq)},
                headers=DEFAULT_HEADERS,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            price_list = resp.json()
        except httpx.HTTPError as e:
            logger.warning("[SAFE_JEONSE] 시세 조회 실패: %s", e)
            return None

        if not price_list:
            logger.info("[SAFE_JEONSE] 시세 데이터 없음: aptSeq=%s", apt_seq)
            return None

        best_match = self._find_closest_area(price_list, exclusive_area)
        if not best_match:
            return None

        # 가격 파싱 (만원 단위 -> 원 단위), 하한가 기준
        try:
            lower = (
                best_match.get("MASTER_LOWER_PRICE")
                or best_match.get("lowerPrice")
                or best_match.get("LOWER_PRICE")
            )

            if lower:
                raw_price = float(str(lower).replace(",", "").strip())
            else:
                # 하한가 없으면 avgPrice 사용 (테스트 fixture용)
                raw_price = (
                    best_match.get("avgPrice")
                    or best_match.get("AVG_PRICE")
                    or best_match.get("OUT_PRICE")
                    or best_match.get("avg")
                    or 0
                )
                if isinstance(raw_price, str):
                    raw_price = float(raw_price.replace(",", "").strip())

            price = int(float(raw_price)) * 10_000
        except (ValueError, TypeError) as e:
            raise DataParsingError("safe_jeonse", f"가격 파싱 실패: {raw_price}") from e

        lower_price_raw = (
            best_match.get("MASTER_LOWER_PRICE")
            or best_match.get("lowerPrice")
            or best_match.get("LOWER_PRICE")
        )
        upper_price_raw = (
            best_match.get("MASTER_UPPER_PRICE")
            or best_match.get("upperPrice")
            or best_match.get("UPPER_PRICE")
        )
        household_cnt = (
            best_match.get("PYONG_CNT")
            or best_match.get("householdCnt")
            or best_match.get("HOUSEHOLD_CNT")
        )

        return {
            "price": price,
            "raw": {
                "apt_seq": apt_seq,
                "priv_area": best_match.get("PRIV_AREA") or best_match.get("privArea"),
                "lower_price": lower_price_raw,
                "upper_price": upper_price_raw,
                "household_cnt": household_cnt,
            },
        }

    @staticmethod
    def _find_closest_area(price_list: list[dict], target_area: float) -> dict | None:
        """전용면적이 가장 근접한 항목을 반환한다.

        Input:
            price_list (list[dict]): 면적별 시세 목록
            target_area (float): 찾고자 하는 전용면적 (㎡)

        Output:
            dict | None: 가장 근접한 면적의 시세 정보, 없으면 None
        """
        best: dict | None = None
        min_diff = float("inf")

        area_fields = ["PRIV_AREA", "privArea", "PYONG", "pyong", "area"]

        for item in price_list:
            area = None
            for field in area_fields:
                area = item.get(field)
                if area is not None:
                    break

            if area is None:
                continue

            try:
                if isinstance(area, str):
                    area = area.replace("㎡", "").replace(",", "").strip()
                diff = abs(float(area) - target_area)
            except (ValueError, TypeError):
                continue

            if diff < min_diff:
                min_diff = diff
                best = item

        return best

    async def health_check(self) -> bool:
        """R-Tech API 가용성을 확인한다.

        Output:
            bool: API 접근 가능하면 True
        """
        try:
            resp = await self.http_client.get(
                f"{self.BASE_URL}/land/landMap.do",
                timeout=self.timeout,
            )
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    # ────────────────────────────────────────────
    # 추가 조회 메서드
    # ────────────────────────────────────────────

    async def get_building_info(self, apt_seq: int | str) -> dict | None:
        """건물 기본 정보를 조회한다.

        Input:
            apt_seq (int | str): 단지 식별자 (SEQ)

        Output:
            dict | None: 건물 정보 (이름, 주소, 준공년도, 세대수 등), 실패 시 None
        """
        await self._ensure_session()

        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/smallComplex/getMPInfo.do",
                data={"aptSeq": str(apt_seq)},
                headers=DEFAULT_HEADERS,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as e:
            logger.warning("[SAFE_JEONSE] 건물 정보 조회 실패: %s", e)
            return None

    async def get_dong_list(self, apt_seq: int | str) -> list[dict]:
        """건물 동 목록을 조회한다.

        Input:
            apt_seq (int | str): 단지 식별자 (SEQ)

        Output:
            list[dict]: 동 목록
        """
        await self._ensure_session()

        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/smallComplex/selectMPDong.do",
                data={"aptSeq": str(apt_seq)},
                headers=DEFAULT_HEADERS,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            result = resp.json()
            return result if isinstance(result, list) else []
        except httpx.HTTPError as e:
            logger.warning("[SAFE_JEONSE] 동 목록 조회 실패: %s", e)
            return []

    async def get_ho_list(self, apt_seq: int | str, dong: str) -> list[dict]:
        """건물 호 목록을 조회한다.

        Input:
            apt_seq (int | str): 단지 식별자 (SEQ)
            dong (str): 동 코드

        Output:
            list[dict]: 호 목록
        """
        await self._ensure_session()

        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/smallComplex/selectMPHo.do",
                data={"aptSeq": str(apt_seq), "dong": dong},
                headers=DEFAULT_HEADERS,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            result = resp.json()
            return result if isinstance(result, list) else []
        except httpx.HTTPError as e:
            logger.warning("[SAFE_JEONSE] 호 목록 조회 실패: %s", e)
            return []

    async def get_real_price_history(
        self,
        apt_seq: int | str,
        priv_area: str,
        trade_type: str = "S",
    ) -> list[dict]:
        """실거래 내역을 조회한다.

        Input:
            apt_seq (int | str): 단지 식별자 (SEQ)
            priv_area (str): 전용면적
            trade_type (str): 거래 유형 (S: 매매, J: 전세, 기본값 S)

        Output:
            list[dict]: 실거래 내역 목록
        """
        await self._ensure_session()

        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/smallComplex/getRealPriceMPMonthlyList.do",
                data={
                    "aptSeq": str(apt_seq),
                    "privArea": priv_area,
                    "tradeType": trade_type,
                },
                headers=DEFAULT_HEADERS,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            result = resp.json()
            return result if isinstance(result, list) else []
        except httpx.HTTPError as e:
            logger.warning("[SAFE_JEONSE] 실거래 내역 조회 실패: %s", e)
            return []

    async def fetch_jeonse_price(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """전세 시세를 조회한다.

        Input:
            query (EnrichedPriceQuery): 시세 조회 쿼리

        Output:
            PriceResult | None: 전세 시세 결과, 실패 시 None

        Exception:
            DataParsingError: 가격 파싱 실패 시 발생

        Description:
            - 소규모단지의 경우 getMpPriceAreaList.do는 매매가만 제공한다.
            - 실거래 내역에서 전세 가격을 조회한다.
        """
        await self._ensure_session()

        addr_key = self._extract_address_key(query.address)
        lat = addr_key.get("lat")
        lng = addr_key.get("lng")
        building_name = addr_key.get("building_name", "")
        bjdong = addr_key.get("bjdong", "")

        house_list = await self._resolve_house_list(
            lat=lat,
            lng=lng,
            building_name=building_name,
            bjdong=bjdong,
        )

        if not house_list:
            return None

        house_info = self._find_house_by_name(house_list, addr_key["building_name"])
        if not house_info:
            return None

        apt_seq = house_info.get("APT_SEQ") or house_info.get("aptSeq")
        if not apt_seq:
            return None

        try:
            resp = await self.http_client.post(
                f"{self.BASE_URL}/smallComplex/getMpPriceAreaList.do",
                data={"aptSeq": str(apt_seq)},
                headers=DEFAULT_HEADERS,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            price_list = resp.json()
        except httpx.HTTPError:
            return None

        if not price_list:
            return None

        best_match = self._find_closest_area(price_list, query.exclusive_area)
        if not best_match:
            return None

        priv_area = best_match.get("PRIV_AREA") or best_match.get("privArea") or ""

        jeonse_history = await self.get_real_price_history(
            apt_seq=apt_seq,
            priv_area=priv_area,
            trade_type="J",
        )

        if not jeonse_history:
            logger.info("[SAFE_JEONSE] 전세 실거래 내역 없음: aptSeq=%s", apt_seq)
            return None

        latest = jeonse_history[0]
        try:
            raw_price = (
                latest.get("price")
                or latest.get("PRICE")
                or latest.get("dealPrice")
                or 0
            )
            if isinstance(raw_price, str):
                raw_price = raw_price.replace(",", "").strip()
            price = int(float(raw_price)) * 10_000
        except (ValueError, TypeError) as e:
            raise DataParsingError(
                "safe_jeonse", f"전세가격 파싱 실패: {raw_price}"
            ) from e

        return PriceResult(
            source=self.source_name,
            price=price,
            price_type="전세실거래가",
            raw_data={
                "apt_seq": apt_seq,
                "priv_area": priv_area,
                "deal_price": raw_price,
                "deal_date": latest.get("dealDate") or latest.get("DEAL_DATE"),
            },
            retrieved_at=datetime.now(UTC),
        )
