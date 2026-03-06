"""공동주택 공시가격 Selenium 클라이언트.

Selenium 봇을 비동기로 래핑하여 다른 price client들과 동일한 인터페이스를 제공한다.
BaseClient를 상속하지 않고 별도 구현한다 (Selenium은 동기 방식이므로).

사용 예시:
    client = RealtyPriceSeleniumClient()
    result = await client.fetch_price(query)  # 다른 클라이언트와 동일한 인터페이스

이 파일이 clients/ 폴더에 있는 이유:
- service 레이어에서 다른 클라이언트와 동일하게 사용 가능
- fetch_price(query) 메서드로 통일된 인터페이스 제공
- 내부적으로 asyncio.to_thread()를 사용하여 동기 Selenium을 비동기로 래핑


[ 결과 선택 로직 (PriceResult 생성 규칙) ]

Selenium 조회 결과는 동일 단지 내 여러 동/호, 여러 면적, 여러 기준연도가 함께
반환될 수 있으므로 다음 우선순위로 최종 가격을 결정한다.

우선순위 : 최신 기준일 → 동/호 일치(있으면) → 면적 최접근 → 비슷하면 평균

"""

from __future__ import annotations

import asyncio  # 동기 작업은 별도 스레드로 보내기 위함.
import logging
from datetime import UTC, datetime

from app.domains.checklist.utils.price.enums import PriceSource
from app.domains.checklist.utils.price.schemas import EnrichedPriceQuery, PriceResult
from app.domains.checklist.utils.price.clients.selenium_bot.realtyprice_bot import (
    ApartmentPriceResult,
    RealtyPriceSeleniumBot,
)

logger = logging.getLogger("price.client.realtyprice_selenium")


class RealtyPriceSeleniumClient:
    """공동주택 공시가격 Selenium 클라이언트.

    BaseClient를 상속하지 않는 이유:
    - BaseClient는 httpx.AsyncClient 기반
    - Selenium은 동기 blocking 방식이므로 asyncio.to_thread로 래핑
    - HTTP retry/timeout 로직이 Selenium에는 적용되지 않음

    대신 동일한 fetch_price() 인터페이스를 제공하여
    service 레이어에서 투명하게 사용 가능하다.
    """

    def __init__(self, headless: bool = True) -> None:
        """클라이언트를 초기화한다.

        Input:
            headless (bool): headless 모드 여부 (기본값: True)

        Output:
            None

        Exception:
            없음

        Description:
            - Selenium 드라이버 설정을 위한 headless 옵션을 저장한다.
        """
        self.headless = headless

    @property
    def source_name(self) -> str:
        return "realtyprice_selenium"

    @property
    def source(self) -> PriceSource:
        return PriceSource.REALTYPRICE

    @property
    def is_crawling(self) -> bool:
        return True  # Selenium은 크롤링으로 분류

    async def fetch_price(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """공동주택 공시가격을 조회한다.

        Input:
            query (EnrichedPriceQuery): 주소, 주거유형, 전용면적, 동/호 정보 포함

        Output:
            PriceResult | None: 공시가격 결과, 실패 시 None

        Exception:
            없음 (내부에서 catch하여 None 반환)

        Description:
            - asyncio.to_thread()로 동기 Selenium 작업을 비동기 래핑한다.
            - FastAPI 메인 서버가 멈추지 않으면서 크롤링 작업이 백그라운드에서 실행된다.
        """
        try:
            result = await asyncio.to_thread(
                self._sync_fetch, query
            )  # 동기 작업을 별도 스레드로 실행하여 비동기 인터페이스 제공
            return result
        except Exception as e:
            logger.error("Selenium 조회 실패: %s", e)
            return None

    def _sync_fetch(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """동기 조회 로직을 수행한다.

        Input:
            query (EnrichedPriceQuery): 주소, 주거유형, 전용면적, 동/호 정보 포함

        Output:
            PriceResult | None: 공시가격 결과, 실패 시 None

        Exception:
            없음 (Selenium 봇 내부에서 처리)

        Description:
            - asyncio.to_thread로 호출되는 동기 메서드이다.
            - 필수 필드(시도, 시군구, 도로명주소, 건물명) 검증 후 봇을 실행한다.
        """
        address = query.address

        # 필수 필드 검증
        if not address.sido or not address.sigungu:
            logger.warning("시도/시군구 정보 없음")
            return None

        if not address.road_address:
            logger.warning("도로명주소 정보 없음")
            return None

        if not address.building_name:
            logger.warning("건물명(단지명) 정보 없음")
            return None

        # Selenium 봇 실행
        bot = RealtyPriceSeleniumBot(headless=self.headless)
        results = bot.search(
            sido=address.sido,
            sigungu=address.sigungu,
            road_address=address.road_address,
            building_name=address.building_name,
            dong=query.dong or address.dong,
            ho=query.ho or address.ho,
        )

        if not results:
            logger.info("조회 결과 없음: %s", address.building_name)
            return None

        # 결과 매칭: 전용면적이 가장 가까운 항목 선택
        return self._build_price_result(results, query)

    def _build_price_result(
        self,
        results: list[ApartmentPriceResult],
        query: EnrichedPriceQuery,
    ) -> PriceResult | None:
        """조회 결과에서 PriceResult를 생성한다.

        Input:
            results (list[ApartmentPriceResult]): Selenium 봇 조회 결과 목록
            query (EnrichedPriceQuery): 원본 쿼리 (전용면적, 동/호 정보)

        Output:
            PriceResult | None: 최종 선택된 공시가격, 없으면 None

        Exception:
            없음

        Description:
            - 선택 우선순위: 최신 연도 → 동/호 일치 → 면적 최접근 → 비슷하면 평균
        """
        if not results:
            return None

        # 1. 최신 연도 필터링
        latest_year = self._get_latest_year(results)
        latest_results = [r for r in results if latest_year in r.notice_date]

        if not latest_results:
            latest_results = results

        # 2. 동/호 일치 필터링 (있으면 우선)
        target_dong = query.dong or (query.address.dong if query.address else None)
        target_ho = query.ho or (query.address.ho if query.address else None)

        if target_dong or target_ho:
            matched = self._filter_by_dong_ho(latest_results, target_dong, target_ho)
            if matched:
                latest_results = matched

        # 3. 전용면적 매칭 + 비슷한 면적은 평균
        target_area = query.exclusive_area
        best_result, avg_price = self._select_by_area(latest_results, target_area)

        if best_result is None:
            return None

        # 평균 가격 사용 (비슷한 면적이 여러 개인 경우)
        final_price = avg_price if avg_price else best_result.price

        logger.info(
            "공시가격 조회 성공: %s %s동 %s호 → %s원 (면적: %.2f㎡, 기준일: %s)",
            best_result.apt_name,
            best_result.dong,
            best_result.ho,
            f"{final_price:,}",
            best_result.exclusive_area,
            best_result.notice_date,
        )

        return PriceResult(
            source=self.source_name,
            price=final_price,
            price_type="공동주택공시가격",
            raw_data={
                "notice_date": best_result.notice_date,
                "apt_name": best_result.apt_name,
                "dong": best_result.dong,
                "ho": best_result.ho,
                "exclusive_area": best_result.exclusive_area,
                "method": "selenium",
            },
            retrieved_at=datetime.now(UTC),
        )

    @staticmethod
    def _get_latest_year(results: list[ApartmentPriceResult]) -> str:
        """결과에서 최신 연도를 추출한다.

        Input:
            results (list[ApartmentPriceResult]): 조회 결과 목록

        Output:
            str: 최신 연도 문자열 (예: "2025"), 없으면 빈 문자열

        Exception:
            없음

        Description:
            - notice_date 형식 "2025.1.1"에서 연도 부분을 파싱한다.
        """
        years = []
        for r in results:
            try:
                year = r.notice_date.split(".")[0]
                years.append(int(year))
            except (ValueError, IndexError):
                continue
        return str(max(years)) if years else ""

    @staticmethod
    def _filter_by_dong_ho(
        results: list[ApartmentPriceResult],
        target_dong: str | None,
        target_ho: str | None,
    ) -> list[ApartmentPriceResult]:
        """동/호가 일치하는 결과만 필터링한다.

        Input:
            results (list[ApartmentPriceResult]): 조회 결과 목록
            target_dong (str | None): 대상 동 번호
            target_ho (str | None): 대상 호 번호

        Output:
            list[ApartmentPriceResult]: 필터링된 결과 목록

        Exception:
            없음

        Description:
            - 숫자만 추출하여 비교한다 (예: "102동" → "102").
        """
        import re

        matched = []
        for r in results:
            dong_match = True
            ho_match = True

            if target_dong:
                # 숫자만 추출해서 비교
                r_dong = re.sub(r"[^\d]", "", r.dong)
                t_dong = re.sub(r"[^\d]", "", target_dong)
                dong_match = r_dong == t_dong

            if target_ho:
                r_ho = re.sub(r"[^\d]", "", r.ho)
                t_ho = re.sub(r"[^\d]", "", target_ho)
                ho_match = r_ho == t_ho

            if dong_match and ho_match:
                matched.append(r)

        return matched

    @staticmethod
    def _select_by_area(
        results: list[ApartmentPriceResult],
        target_area: float,
        tolerance: float = 1.0,
    ) -> tuple[ApartmentPriceResult | None, int | None]:
        """전용면적이 가장 가까운 항목을 선택한다.

        Input:
            results (list[ApartmentPriceResult]): 조회 결과 목록
            target_area (float): 대상 전용면적 (㎡)
            tolerance (float): 비슷한 면적 판단 허용 오차 (㎡, 기본값: 1.0)

        Output:
            tuple[ApartmentPriceResult | None, int | None]: (대표 결과, 평균 가격)

        Exception:
            없음

        Description:
            - 면적 차이가 가장 작은 항목을 선택한다.
            - 비슷한 면적(허용 오차 이내)이 여러 개면 평균 가격을 함께 반환한다.
        """
        if not results:
            return None, None

        # 면적 차이 계산
        with_diff = [(r, abs(r.exclusive_area - target_area)) for r in results]
        with_diff.sort(key=lambda x: x[1])

        best_result = with_diff[0][0]
        min_diff = with_diff[0][1]

        # 비슷한 면적(허용 오차 이내) 찾기
        similar = [r for r, diff in with_diff if diff <= min_diff + tolerance]

        if len(similar) > 1:
            # 평균 가격 계산
            avg_price = sum(r.price for r in similar) // len(similar)
            return best_result, avg_price

        return best_result, None

    async def health_check(self) -> bool:
        """사이트 접근 가능 여부를 확인한다.

        Input:
            없음

        Output:
            bool: 사이트 응답 성공 여부

        Exception:
            없음 (내부에서 catch)

        Description:
            - Selenium 드라이버 실행 비용이 크므로 HTTP GET으로만 확인한다.
        """
        import httpx

        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    "https://www.realtyprice.kr/notice/town/siteLink.htm",
                    timeout=10,
                )
                return resp.status_code == 200
        except httpx.HTTPError:
            return False
