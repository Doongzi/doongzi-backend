"""
국세청 홈택스 기준시가 조회 클라이언트.

[배경: WebSquare 기반 내부 API 역추적]
- 홈택스 화면은 WebSquare(WebSquare5) 기반으로, XML 화면 정의 + DataCollection(DataMap/DataList) + Submission으로 동작한다.
- 화면의 DataMap(dma_search_s1/s2)은 "화면 상태 저장소"이며, Submission은 호출 시점에 DataMap 전체를 JSON으로 전송한다.
- 서버 공통 엔드포인트는 /wqAction.do 이고, actionId(예: ATESFAAA023R01~R06)로 실제 로직을 분기한다.

[API 파라미터 참고]
- WebSquare 원본에서는 DataMap 전체(누적 상태)를 전송하지만,
  실제 테스트 결과 R05는 kabSctrBldNo, kabSctrBldFlorNo, kabSctrBldHoNo 등 핵심 키만으로도 정상 응답한다.
- 향후 서버 정책 변경으로 빈 응답이 발생할 경우, R01부터의 모든 파라미터를 누적하여 전송하는 방식으로 수정 필요.

[기능]
국세청 홈택스에서 오피스텔·상업용 건물의 기준시가(단위면적당 ㎡ 기준시가)를 조회한다.
그룹 A Rank 2에서 공시가격 대안으로 사용된다 (오피스텔은 공동주택 공시가격이 없으므로).

API: teht.hometax.go.kr/wqAction.do (JSON API, 공개 API 아님.)
필요 주소키: 법정동코드(ldCd, 10자리) + 번지/호, 또는 도로명 + 본번/부번

API 체인 (법정동 경로):
  R01  법정동코드+번지 → 건물 목록 (kabSctrBldNo 획득)
  R02  건물번호 → 동 목록
  R03  건물번호 → 층 목록  (kabSctrBldFlorNo 획득)
  R04  건물번호+층번호 → 호 목록  (kabSctrBldHoNo 획득)
  R05  건물번호+층+호 → 기준시가 (notcPrc, bldTotaSfl)

API 체인 (도로명 경로):
  R06  도로명 → 도로명코드 목록 (roadNmCd 획득)
  R01  roadNmCd → 건물 목록 (이후 동일)
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

import httpx

from app.domains.checklist.utils.price.address import ResolvedAddress
from app.domains.checklist.utils.price.clients import ClientFactory
from app.domains.checklist.utils.price.clients.base_client import BaseClient
from app.domains.checklist.utils.price.enums import PriceSource
from app.domains.checklist.utils.price.schemas import EnrichedPriceQuery, PriceResult

logger = logging.getLogger("price.client.hometax")


@ClientFactory.register(PriceSource.HOMETAX)
class HometaxClient(BaseClient):
    """국세청 홈택스 기준시가 조회 (JSON API).

    - JSON POST 기반 (크롤링 아님)
    - 법정동코드(10자리) + 번지/호 경로로 건물 검색
    - 5-step 체인: R01 → R02 → R03 → R04 → R05
    - 결과: 단위면적당(㎡) 기준시가(원) = notcPrc, 건물면적(㎡) = bldTotaSfl
    """

    BASE_URL = "https://teht.hometax.go.kr/wqAction.do"
    SCREEN_ID = "UTESFAAM13"
    ACTION_PREFIX = "ATESFAAA023"  # actionId의 공통 접두사

    # ─── BaseClient abstracts ──────────────────────────────

    @property
    def source_name(self) -> str:
        return "hometax"

    @property
    def source(self) -> PriceSource:
        return PriceSource.HOMETAX

    @property
    def base_url(self) -> str:
        return self.BASE_URL

    @property
    def is_crawling(self) -> bool:
        return False

    # ─── 주소키 추출 ──────────────────────────────────────

    def _extract_address_key(self, address: ResolvedAddress) -> dict:
        """
        ResolvedAddress에서 홈택스 API 호출에 필요한 주소 키를 추출한다.

        Input:
            address (ResolvedAddress): 파싱된 주소 정보

        Output:
            dict: ld_cd(법정동코드), bunj(본번), ho(부번), building_name 포함

        Description:
            - 법정동코드(10자리), 본번/부번을 추출하여 R01 API 호출에 사용한다.
        """
        return {
            "ld_cd": address.bjdong_code,
            "bunj": address.bonbun or "0",
            "ho": address.bubun or "0",
            "building_name": address.building_name or "",
        }

    # ─── 공통 API 호출 ────────────────────────────────────

    async def _call_action(self, action_suffix: str, body: dict) -> dict:
        """
        홈택스 wqAction.do 엔드포인트에 JSON POST 요청을 보낸다.

        Input:
            action_suffix (str): "R01", "R02", ... "R06" 등 actionId 접미사
            body (dict): dma_search_s1 또는 dma_search_s2에 해당하는 JSON body

        Output:
            dict: API 응답 JSON

        Exception:
            httpx.HTTPStatusError: HTTP 상태 코드가 4xx/5xx인 경우 발생

        Description:
            - actionId는 ACTION_PREFIX + action_suffix 형태로 조합된다.
            - screenId, popupYn 등 공통 파라미터를 쿼리스트링으로 전달한다.
        """
        params = {
            "actionId": f"{self.ACTION_PREFIX}{action_suffix}",
            "screenId": self.SCREEN_ID,
            "popupYn": "false",
            "realScreenId": "",
        }
        resp = await self.http_client.post(
            self.BASE_URL,
            params=params,
            content=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()

    # ─── Step 1: R01 건물 목록 조회 ───────────────────────

    async def _search_buildings(self, addr_key: dict) -> list[dict]:
        """
        법정동코드 + 번지/호로 건물 목록을 조회한다 (R01, inqrCl=1).

        Input:
            addr_key (dict): ld_cd(법정동코드), bunj(본번), ho(부번) 포함

        Output:
            list[dict]: 건물 목록 (kabSctrBldNo, kabSctrBldBlckAdr 등 포함)

        Description:
            - inqrCl=1 파라미터로 법정동 경로 건물 검색을 수행한다.
        """
        body = {
            "inqrCl": "1",
            "ldCd": addr_key["ld_cd"],
            "bunj": addr_key["bunj"],
            "ho": addr_key["ho"],
        }
        data = await self._call_action("R01", body)
        return data.get("cmrcTsvCmchInqrDVOList", [])

    async def _search_buildings_by_road(self, road_nm_cd: str) -> list[dict]:
        """
        도로명코드로 건물 목록을 조회한다 (R01, inqrCl=2).

        Input:
            road_nm_cd (str): 도로명코드 (R06에서 획득)

        Output:
            list[dict]: 건물 목록 (kabSctrBldNo, kabSctrBldBlckAdr 등 포함)

        Description:
            - inqrCl=2 파라미터로 도로명 경로 건물 검색을 수행한다.
        """
        body = {
            "inqrCl": "2",
            "roadNmCd": road_nm_cd,
        }
        data = await self._call_action("R01", body)
        return data.get("cmrcTsvCmchInqrDVOList", [])

    # ─── Step 2: R02 건물동 조회 ──────────────────────────

    async def _get_building_dongs(self, bld_no: int) -> list[dict]:
        """
        건물번호로 동 목록을 조회한다 (R02, inqrCl=1).

        Input:
            bld_no (int): 건물번호 (kabSctrBldNo)

        Output:
            list[dict]: 동 목록 (kabSctrBldDnadr 등 포함)
        """
        body = {"inqrCl": "1", "kabSctrBldNo": bld_no}
        data = await self._call_action("R02", body)
        return data.get("cmrcTsvCmchInqrDVOList", [])

    # ─── Step 3: R03 건물층 조회 ──────────────────────────

    async def _get_building_floors(self, bld_no: int) -> list[dict]:
        """
        건물번호로 층 목록을 조회한다 (R03, inqrCl=2).

        Input:
            bld_no (int): 건물번호 (kabSctrBldNo)

        Output:
            list[dict]: 층 목록 (kabSctrBldFlorNo, kabSctrBldFlorAdr 등 포함)
        """
        body = {"inqrCl": "2", "kabSctrBldNo": bld_no}
        data = await self._call_action("R03", body)
        return data.get("cmrcTsvCmchInqrDVOList", [])

    # ─── Step 4: R04 건물호 조회 ──────────────────────────

    async def _get_building_hos(self, bld_no: int, flor_no: int) -> list[dict]:
        """
        건물번호 + 층번호로 호 목록을 조회한다 (R04, inqrCl=3).

        Input:
            bld_no (int): 건물번호 (kabSctrBldNo)
            flor_no (int): 층번호 (kabSctrBldFlorNo)

        Output:
            list[dict]: 호 목록 (kabSctrBldHoNo, kabSctrBldHoAdr, dplcYn 등 포함)
        """
        body = {
            "inqrCl": "3",
            "kabSctrBldNo": bld_no,
            "kabSctrBldFlorNo": flor_no,
        }
        data = await self._call_action("R04", body)
        return data.get("cmrcTsvCmchInqrDVOList", [])

    # ─── Step 5: R05 기준시가 조회 ────────────────────────

    async def _get_standard_price(
        self,
        bld_no: int,
        flor_no: int,
        ho_no: int,
        dplc_yn: str = "N",
        notc_dt: str = "",
    ) -> list[dict]:
        """
        건물번호+층+호로 기준시가를 조회한다 (R05).

        Input:
            bld_no (int): 건물번호 (kabSctrBldNo)
            flor_no (int): 층번호 (kabSctrBldFlorNo)
            ho_no (int): 호번호 (kabSctrBldHoNo)
            dplc_yn (str): 중복 여부 (기본값: "N")
            notc_dt (str): 고시일자 필터 (기본값: "" 전체 조회)

        Output:
            list[dict]: 연도별 기준시가 목록 (notcDt, notcPrc, bldTotaSfl 포함)
        """
        body = {
            "inqrCl": "3",
            "kabSctrBldNo": bld_no,
            "kabSctrBldFlorNo": flor_no,
            "kabSctrBldHoNo": ho_no,
            "notcDt": notc_dt,
            "kabSctrBldHoAdr": "",
            "dplcYn": dplc_yn,
        }
        data = await self._call_action("R05", body)
        return data.get("cmrcTsvCmchInqrDVOList", [])

    # ─── Step 0 (선택): R06 도로명 검색 ──────────────────

    async def _search_road_name(self, road_nm: str) -> list[dict]:
        """
        도로명으로 도로명코드 목록을 조회한다 (R06).

        Input:
            road_nm (str): 검색할 도로명 (예: "회기로")

        Output:
            list[dict]: 도로명코드 목록 (roadNmCd, sidoNm, sggNm, ymdgNm, roadNm 등 포함)

        Description:
            - 도로명 경로 조회 시 첫 단계로 사용된다.
            - 반환된 roadNmCd를 _search_buildings_by_road()에 전달한다.
        """
        body = {"roadNm": road_nm}
        data = await self._call_action("R06", body)
        return data.get("roadNmAdrAdmDVOList", [])

    # ─── 건물 선택 로직 ───────────────────────────────────

    def _select_building(
        self,
        buildings: list[dict],
        building_name: str | None = None,
    ) -> dict | None:
        """
        건물 목록에서 매칭되는 건물을 선택한다.

        Input:
            buildings (list[dict]): 건물 목록 (R01 응답)
            building_name (str | None): 찾을 건물명 (기본값: None)

        Output:
            dict | None: 선택된 건물 dict, 목록이 비어있으면 None

        Description:
            - 건물명(kabSctrBldBlckAdr)이 일치하는 것을 우선 선택한다.
            - 매칭되는 건물명이 없으면 첫 번째 결과를 반환한다.
        """
        if not buildings:
            return None
        if building_name:
            for bld in buildings:
                name = bld.get("kabSctrBldBlckAdr", "")
                if building_name in name or name in building_name:
                    return bld
        return buildings[0]

    def _extract_floor_from_ho(self, ho: str | None) -> tuple[str | None, bool]:
        """
        호 번호에서 층 정보와 지하 여부를 유추한다.

        Input:
            ho (str | None): 호 번호 (예: "101", "B101", "지하101")

        Output:
            tuple[str | None, bool]: (층 번호 문자열, 지하층 여부)

        Description:
            - "101" → ("1", False): 지상 1층 1호
            - "1503" → ("15", False): 지상 15층 3호
            - "B101" → ("1", True): 지하 1층 1호
            - "지하101" → ("1", True): 지하 1층 1호
            - 3자리 호수는 첫 자리, 4자리 호수는 앞 두 자리를 층으로 추출한다.
        """
        if not ho:
            return None, False

        # 지하 여부 체크 (대소문자 B, 혹은 '지하' 문자열)
        is_basement = "B" in ho.upper() or "지하" in ho

        # 숫자만 추출
        digits = "".join(filter(str.isdigit, ho))
        if not digits or len(digits) < 2:
            return None, is_basement

        # 3자리: 1XX → 1층, 4자리: 15XX → 15층
        if len(digits) == 3:
            return digits[0], is_basement  # 101 → 1
        elif len(digits) == 4:
            return digits[:2].lstrip("0") or "0", is_basement  # 1503 → 15
        else:
            return None, is_basement

    def _select_floor(
        self,
        floors: list[dict],
        target_floor: str | None = None,
        is_basement: bool = False,
    ) -> dict | None:
        """
        층 목록에서 매칭되는 층을 선택한다.

        Input:
            floors (list[dict]): 층 목록 (R03 응답)
            target_floor (str | None): 찾을 층 번호 (예: "1", "15")
            is_basement (bool): 지하층 여부 (기본값: False)

        Output:
            dict | None: 선택된 층 dict, 목록이 비어있으면 None

        Description:
            - is_basement=True면 "지하층{N}", False면 "지상층{N}" 패턴으로 매칭한다.
            - 매칭 우선순위: 1) 정확 매칭 2) prefix+숫자 부분 일치 3) 첫 번째 층
        """
        if not floors:
            return None

        if target_floor:
            prefix = "지하층" if is_basement else "지상층"
            target_pattern = f"{prefix}{target_floor}"

            # 1차: 정확 매칭 (예: "지상층1", "지하층2")
            for f in floors:
                adr = f.get("kabSctrBldFlorAdr", "")
                if adr == target_pattern:
                    return f

            # 2차: prefix + 숫자 부분 일치
            for f in floors:
                adr = f.get("kabSctrBldFlorAdr", "")
                if prefix in adr and target_floor in adr:
                    return f

        return floors[0]

    def _select_ho(
        self,
        hos: list[dict],
        target_ho: str | None = None,
    ) -> dict | None:
        """
        호 목록에서 매칭되는 호를 선택한다.

        Input:
            hos (list[dict]): 호 목록 (R04 응답)
            target_ho (str | None): 찾을 호 번호 (예: "101", "101호")

        Output:
            dict | None: 선택된 호 dict, 목록이 비어있으면 None

        Description:
            - 매칭 우선순위: 1) 정확 일치 2) 숫자만 추출하여 비교 3) 첫 번째 호
            - 예: "101"과 "101호"는 숫자 추출 비교로 동일하게 매칭된다.
        """
        if not hos:
            return None
        if target_ho:
            # 숫자만 추출하는 헬퍼
            target_digits = "".join(filter(str.isdigit, target_ho))

            # 1차: 정확 일치
            for h in hos:
                adr = str(h.get("kabSctrBldHoAdr", ""))
                if target_ho == adr:
                    return h

            # 2차: 숫자만 추출하여 비교 (예: "101" vs "101호")
            if target_digits:
                for h in hos:
                    adr = str(h.get("kabSctrBldHoAdr", ""))
                    adr_digits = "".join(filter(str.isdigit, adr))
                    if target_digits == adr_digits:
                        return h

        return hos[0]

    # ─── _do_fetch 메인 로직 ──────────────────────────────

    async def _do_fetch(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """
        국세청 기준시가를 조회한다.

        Input:
            query (EnrichedPriceQuery): 주소, 주거유형, 전용면적, 동/호 정보 포함

        Output:
            PriceResult | None: 기준시가 결과, 조회 실패 시 None

        Description:
            - 법정동코드 + 번지/호 → R01 → R02 → R03 → R04 → R05 체인 실행.
            - 최신 연도의 notcPrc(단위면적당 ㎡ 기준시가, 원)를 반환한다.
        """
        addr_key = self._extract_address_key(query.address)
        # 로깅용 컨텍스트 (단계별로 누적)
        ctx = {
            "ldCd": addr_key["ld_cd"],
            "bunj": addr_key["bunj"],
            "bubun": addr_key["ho"],
            "building_name": addr_key["building_name"],
            "query_ho": query.ho,
        }

        # ── Step 1: R01 건물 검색 ──
        buildings = await self._search_buildings(addr_key)
        if not buildings:
            logger.info("[HOMETAX] R01 건물 검색 결과 없음: %s", ctx)
            return None

        building = self._select_building(buildings, addr_key["building_name"])
        if building is None:
            logger.info("[HOMETAX] R01 건물 선택 실패 (매칭 없음): %s", ctx)
            return None

        bld_no: int = building["kabSctrBldNo"]
        bld_name: str = building.get("kabSctrBldBlckAdr", "")
        ctx["kabSctrBldNo"] = bld_no
        ctx["selected_building"] = bld_name

        # ── Step 2: R02 동 조회 ──
        dongs = await self._get_building_dongs(bld_no)
        if not dongs:
            logger.info("[HOMETAX] R02 동 목록 없음: %s", ctx)
            return None

        # ── Step 3: R03 층 조회 ──
        floors = await self._get_building_floors(bld_no)
        if not floors:
            logger.info("[HOMETAX] R03 층 목록 없음: %s", ctx)
            return None

        # 호 번호에서 층 유추 (예: "101" → ("1", False), "B101" → ("1", True))
        target_floor, is_basement = self._extract_floor_from_ho(query.ho)
        floor = self._select_floor(
            floors, target_floor=target_floor, is_basement=is_basement
        )
        if floor is None:
            logger.info(
                "[HOMETAX] R03 층 선택 실패: target_floor=%s, is_basement=%s, %s",
                target_floor,
                is_basement,
                ctx,
            )
            return None

        flor_no: int = floor["kabSctrBldFlorNo"]
        flor_name: str = floor.get("kabSctrBldFlorAdr", "")
        ctx["kabSctrBldFlorNo"] = flor_no
        ctx["selected_floor"] = flor_name

        # ── Step 4: R04 호 조회 ──
        hos = await self._get_building_hos(bld_no, flor_no)
        if not hos:
            logger.info("[HOMETAX] R04 호 목록 없음: %s", ctx)
            return None

        ho = self._select_ho(hos, target_ho=query.ho)
        if ho is None:
            logger.info("[HOMETAX] R04 호 선택 실패: %s", ctx)
            return None

        ho_no: int = ho["kabSctrBldHoNo"]
        ho_name: str = str(ho.get("kabSctrBldHoAdr", ""))
        dplc_yn: str = ho.get("dplcYn", "N")
        ctx["kabSctrBldHoNo"] = ho_no
        ctx["selected_ho"] = ho_name

        # ── Step 5: R05 기준시가 조회 ──
        prices = await self._get_standard_price(bld_no, flor_no, ho_no, dplc_yn)
        if not prices:
            logger.info("[HOMETAX] R05 기준시가 없음: %s", ctx)
            return None

        # 최신 연도 선택 (notcDt 내림차순 첫 번째)
        latest = max(prices, key=lambda p: p.get("notcDt", ""))
        notc_prc: int = latest.get("notcPrc", 0)
        bld_area: float = latest.get("bldTotaSfl", 0.0)

        if notc_prc <= 0:
            logger.info("[HOMETAX] R05 기준시가 0 이하: notcPrc=%s, %s", notc_prc, ctx)
            return None

        logger.debug(
            "[HOMETAX] 조회 성공: %s → %s원/㎡ (%.2f㎡)",
            bld_name,
            f"{notc_prc:,}",
            bld_area,
        )

        return PriceResult(
            source=self.source_name,
            price=notc_prc,
            price_type="국세청기준시가",
            raw_data={
                "ld_cd": addr_key["ld_cd"],
                "building_name": bld_name,
                "kabSctrBldNo": bld_no,
                "kabSctrBldFlorNo": flor_no,
                "kabSctrBldHoNo": ho_no,
                "notcDt": latest.get("notcDt", ""),
                "notcPrc": notc_prc,
                "bldTotaSfl": bld_area,
            },
            retrieved_at=datetime.now(UTC),
        )

    # ─── health_check ─────────────────────────────────────

    async def health_check(self) -> bool:
        """
        홈택스 API 가용성을 확인한다.

        Output:
            bool: API가 정상 응답하면 True, 그렇지 않으면 False

        Description:
            - R06 빈 요청을 보내 resultMsg.result == "S" 여부로 판단한다.
            - httpx.HTTPError 또는 기타 예외 발생 시 False를 반환한다.
        """
        try:
            data = await self._call_action("R06", {"roadNm": ""})
            return data.get("resultMsg", {}).get("result") == "S"
        except (httpx.HTTPError, Exception):
            return False
