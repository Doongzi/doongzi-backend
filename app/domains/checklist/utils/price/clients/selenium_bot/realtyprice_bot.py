"""공동주택 공시가격 조회 Selenium 봇.

realtyprice.kr의 공동주택 공시가격 조회 페이지에서
headless 브라우저로 주소를 입력하고 공시가격을 조회한다.

실행 흐름 (11단계):
    1. 페이지 접속 (/notice/town/siteLink.htm)
    2. sido 선택 (시도) - 텍스트 매칭
    3. sigungu 선택 (시군구) - onchange 로딩 대기
    4. initialword 선택 (도로명 초성) - 한글 초성 추출
    5. road 선택 (도로명) - 텍스트 매칭
    6. 단지명 입력 방식 선택 (radio)
    7. apt 선택 (단지명) - building_name 매칭
    8. dong 선택 (동)
    9. ho 선택 (호)
    10. 검색 버튼 클릭
    11. 결과 테이블 파싱 (tbody#dataList)


Client / Bot 구조 설계 의도
: 하단의 Pros/Cons를 고려하였을 때, 분리하는 것이 유리하다고 판단함.

Pros
- 관심사 분리        : Client는 비동기 인터페이스와 결과 선택 로직을 담당하고, Bot은 Selenium 브라우저 조작에만 집중하도록 역할을 분리하였다.
- 테스트 용이성      : Bot을 Mock으로 대체하면 Selenium 실행 없이 Client 로직만 단위 테스트할 수 있다.
- 재사용성          : Bot은 CLI 스크립트나 별도 도구에서 독립적으로 실행 가능하다.
- 디버깅 편의        : Bot을 headless=False로 실행하면 실제 브라우저 동작을 직접 확인하며 디버깅할 수 있다.
- 의존성 격리        : Selenium 관련 의존성을 selenium/ 디렉토리 내부에 한정하여 관리할 수 있다.

Cons
- 파일 분산         : 하나의 기능이 Client와 Bot 두 파일에 나뉘어 있어 코드 흐름을 따라갈 때 파일 이동이 필요하다.
- 추상화 비용       : 단순 Selenium 작업에 비해 레이어가 추가되어 구조가 과도하게 느껴질 수 있다.
- 로직 중복 가능성   : 주소 검증 등 일부 로직이 Client와 Bot 양쪽에 중복될 가능성이 있다.
- 학습 곡선         : 새 팀원이 구조와 분리 이유를 이해하는 데 추가적인 설명이 필요할 수 있다.

"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

from selenium import webdriver
from selenium.common.exceptions import (
    NoSuchElementException,
    TimeoutException,
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

logger = logging.getLogger("price.selenium.realtyprice")


@dataclass
class ApartmentPriceResult:
    """공동주택 공시가격 조회 결과."""

    notice_date: str  # 공시기준일 (예: "2025.1.1")
    apt_name: str  # 단지명 (예: "도곡푸르지오102동")
    dong: str  # 동
    ho: str  # 호
    exclusive_area: float  # 전용면적 (㎡)
    price: int  # 공시가격 (원)


class RealtyPriceSeleniumBot:
    """realtyprice.kr 공동주택 공시가격 조회 봇."""

    SITE_URL = "https://www.realtyprice.kr/notice/town/siteLink.htm"
    SLEEP_SELECT_LOAD = 0.5  # select 옵션 로딩 대기 (초)
    SLEEP_AFTER_CLICK = 0.3  # 클릭 후 대기 (초)

    def __init__(self, headless: bool = True) -> None:
        """봇을 초기화한다.

        Input:
            headless (bool): headless 모드 여부 (기본값: True)

        Output:
            None

        Exception:
            없음

        Description:
            - ChromeDriver 설정을 위한 옵션을 저장한다.
        """
        self.headless = headless
        self.driver: webdriver.Chrome | None = None
        self.wait: WebDriverWait | None = None

    def _setup_driver(self) -> None:
        """ChromeDriver를 초기화한다.

        Input:
            없음

        Output:
            None

        Exception:
            WebDriverException: 드라이버 초기화 실패 시

        Description:
            - headless 모드, User-Agent 등 옵션을 설정한다.
            - webdriver-manager로 ChromeDriver를 자동 설치한다.
        """
        options = Options()
        if self.headless:
            options.add_argument("--headless=new")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
        options.add_argument("--disable-extensions")
        # User-Agent 설정 (봇 탐지 우회)
        options.add_argument(
            "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )

        self.driver = webdriver.Chrome(
            service=Service(ChromeDriverManager().install()),
            options=options,
        )
        self.wait = WebDriverWait(self.driver, 15)

    def quit(self) -> None:
        """브라우저를 종료한다.

        Input:
            없음

        Output:
            None

        Exception:
            없음

        Description:
            - driver가 존재하면 quit()을 호출하고 None으로 초기화한다.
        """
        if self.driver:
            self.driver.quit()
            self.driver = None
            self.wait = None

    # ──────────────────────────────────────────
    # 유틸리티 메서드
    # ──────────────────────────────────────────

    @staticmethod
    def _extract_initial_consonant(char: str) -> str:
        """한글 문자에서 초성을 추출한다.

        Input:
            char (str): 한글 문자 1개

        Output:
            str: 초성 문자 (ㄱ, ㄴ, ㄷ, ...), 한글이 아니면 원본 반환

        Exception:
            없음

        Description:
            - 한글 음절 범위(가~힣)에서 초성 인덱스를 계산한다.
            - 예: "가" → "ㄱ", "테" → "ㅌ"
        """
        if not char:
            return char

        # 한글 음절 범위: 가(U+AC00) ~ 힣(U+D7A3)
        if "\uac00" <= char <= "\ud7a3":
            code = ord(char) - 0xAC00
            initial_index = code // 588
            initials = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
            return initials[initial_index]
        return char

    @staticmethod
    def _extract_road_name(road_address: str) -> str:
        """도로명주소에서 도로명만 추출한다.

        Input:
            road_address (str): 전체 도로명주소 (예: "서울특별시 강남구 가로수길 12")

        Output:
            str: 도로명만 (예: "가로수길"), 추출 실패 시 빈 문자열

        Exception:
            없음

        Description:
            - realtyprice 사이트의 road select UI에 맞춘 특화 로직이다.
            - "대로", "로", "길"로 끝나는 단어를 정규식으로 추출한다.
        """
        if not road_address:
            return ""

        # 정규식: "로", "길", "대로"로 끝나는 단어 추출 (숫자 포함 가능)
        # 예: "테헤란로", "가로수길", "언주로30길"
        match = re.search(r"(\S*(?:대로|로|길))\s*", road_address)
        if match:
            return match.group(1)

        # Fallback: 공백 분리 후 시도/시군구 다음 토큰
        parts = road_address.split()
        if len(parts) >= 3:
            return parts[2]
        return road_address

    @staticmethod
    def _parse_price(price_text: str) -> int:
        """가격 문자열을 원 단위 정수로 변환한다.

        Input:
            price_text (str): 가격 문자열 (예: "1,158,000,000")

        Output:
            int: 원 단위 정수, 빈 문자열이면 0

        Exception:
            없음

        Description:
            - 콤마 등 숫자가 아닌 문자를 제거하고 int로 변환한다.
        """
        if not price_text:
            return 0
        cleaned = re.sub(r"[^\d]", "", price_text)
        return int(cleaned) if cleaned else 0

    @staticmethod
    def _parse_area(area_text: str) -> float:
        """면적 문자열을 float로 변환한다.

        Input:
            area_text (str): 면적 문자열 (예: "147.21")

        Output:
            float: 면적 (㎡), 빈 문자열이면 0.0

        Exception:
            없음

        Description:
            - 숫자와 소수점 외의 문자를 제거하고 float로 변환한다.
        """
        if not area_text:
            return 0.0
        cleaned = re.sub(r"[^\d.]", "", area_text)
        return float(cleaned) if cleaned else 0.0

    # ──────────────────────────────────────────
    # Select 조작 메서드
    # ──────────────────────────────────────────

    def _wait_for_select_options(
        self, select_id: str, min_options: int = 2, timeout: int = 10
    ) -> Select:
        """select 요소의 옵션이 로딩될 때까지 대기한다.

        Input:
            select_id (str): select 요소의 id
            min_options (int): 최소 옵션 개수 (기본값: 2)
            timeout (int): 타임아웃 초 (기본값: 10)

        Output:
            Select: Selenium Select 객체

        Exception:
            TimeoutException: 타임아웃 발생 시

        Description:
            - 옵션이 min_options 이상 로딩될 때까지 대기한다.
        """
        select_elem = WebDriverWait(self.driver, timeout).until(
            EC.presence_of_element_located((By.ID, select_id))
        )

        # 옵션 로딩 대기
        WebDriverWait(self.driver, timeout).until(
            lambda d: (
                len(Select(d.find_element(By.ID, select_id)).options) >= min_options
            )
        )

        time.sleep(self.SLEEP_SELECT_LOAD)
        return Select(select_elem)

    def _select_by_visible_text_partial(self, select: Select, text: str) -> bool:
        """텍스트 부분 일치로 옵션을 선택한다.

        Input:
            select (Select): Selenium Select 객체
            text (str): 찾을 텍스트

        Output:
            bool: 선택 성공 여부

        Exception:
            없음

        Description:
            - 옵션 텍스트에 text가 포함되거나 text에 옵션이 포함되면 선택한다.
        """
        for option in select.options:
            option_text = option.text.strip()
            if text in option_text or option_text in text:
                select.select_by_visible_text(option_text)
                return True
        return False

    def _select_option(self, select_id: str, text: str, partial: bool = True) -> bool:
        """select 옵션을 선택한다.

        Input:
            select_id (str): select 요소의 id
            text (str): 선택할 텍스트
            partial (bool): 부분 일치 허용 여부 (기본값: True)

        Output:
            bool: 선택 성공 여부

        Exception:
            없음 (내부에서 catch)

        Description:
            - 옵션 로딩을 대기한 후 텍스트로 선택한다.
        """
        try:
            select = self._wait_for_select_options(select_id)
            if partial:
                return self._select_by_visible_text_partial(select, text)
            select.select_by_visible_text(text)
            return True
        except (NoSuchElementException, TimeoutException) as e:
            logger.warning(
                "옵션 선택 실패 (select_id=%s, text=%s): %s", select_id, text, e
            )
            return False

    # ──────────────────────────────────────────
    # 메인 검색 로직
    # ──────────────────────────────────────────

    def search(
        self,
        sido: str,
        sigungu: str,
        road_address: str,
        building_name: str,
        dong: str | None = None,
        ho: str | None = None,
    ) -> list[ApartmentPriceResult]:
        """공동주택 공시가격을 조회한다.

        Input:
            sido (str): 시도명 (예: "서울특별시")
            sigungu (str): 시군구명 (예: "강남구")
            road_address (str): 전체 도로명주소 (예: "서울특별시 강남구 도곡로 407")
            building_name (str): 단지명 (예: "도곡푸르지오")
            dong (str | None): 동 (예: "102", None이면 전체)
            ho (str | None): 호 (예: "701", None이면 전체)

        Output:
            list[ApartmentPriceResult]: 조회 결과 목록, 실패 시 빈 리스트

        Exception:
            없음 (내부에서 catch)

        Description:
            - ChromeDriver를 초기화하고 11단계 검색 프로세스를 수행한다.
            - 종료 시 드라이버를 자동으로 quit한다.
        """
        try:
            self._setup_driver()
            return self._do_search(sido, sigungu, road_address, building_name, dong, ho)
        except Exception as e:
            logger.error("검색 실패: %s", e)
            return []
        finally:
            self.quit()

    def _do_search(
        self,
        sido: str,
        sigungu: str,
        road_address: str,
        building_name: str,
        dong: str | None,
        ho: str | None,
    ) -> list[ApartmentPriceResult]:
        """실제 검색 로직을 수행한다.

        Input:
            sido (str): 시도명
            sigungu (str): 시군구명
            road_address (str): 전체 도로명주소
            building_name (str): 단지명
            dong (str | None): 동
            ho (str | None): 호

        Output:
            list[ApartmentPriceResult]: 조회 결과 목록

        Exception:
            NoSuchElementException: 요소를 찾지 못한 경우
            TimeoutException: 로딩 타임아웃

        Description:
            - driver가 이미 초기화된 상태에서 호출된다.
            - 시도 → 시군구 → 초성 → 도로명 → 단지 → 동 → 호 순으로 선택 후 검색한다.
        """
        # 1. 페이지 접속
        logger.info("페이지 접속: %s", self.SITE_URL)
        self.driver.get(self.SITE_URL)
        time.sleep(1)

        # 2. 시도 선택
        logger.info("시도 선택: %s", sido)
        if not self._select_option("sido", sido):
            logger.error("시도 선택 실패: %s", sido)
            return []
        time.sleep(self.SLEEP_AFTER_CLICK)

        # 3. 시군구 선택 (시도 선택 후 onchange로 로딩됨)
        logger.info("시군구 선택: %s", sigungu)
        if not self._select_option("sigungu", sigungu):
            logger.error("시군구 선택 실패: %s", sigungu)
            return []
        time.sleep(self.SLEEP_AFTER_CLICK)

        # 4. 도로명 초성 선택
        road_name = self._extract_road_name(road_address)
        if not road_name:
            logger.error("도로명 추출 실패: %s", road_address)
            return []

        initial = self._extract_initial_consonant(road_name[0])
        logger.info("도로명 초성 선택: %s (도로명: %s)", initial, road_name)
        if not self._select_option("initialword", initial):
            logger.error("초성 선택 실패: %s", initial)
            return []
        time.sleep(self.SLEEP_AFTER_CLICK)

        # 5. 도로명 선택
        logger.info("도로명 선택: %s", road_name)
        if not self._select_option("road", road_name):
            logger.error("도로명 선택 실패: %s", road_name)
            return []
        time.sleep(self.SLEEP_AFTER_CLICK)

        # 6. 단지명 입력 방식 선택 (기본값: 건물번호 입력=1, 단지명 입력=0)
        # 도로명 선택 후 apt select가 자동 로딩되므로 별도 라디오 변경 불필요

        # 7. 단지명 선택
        logger.info("단지명 선택: %s", building_name)
        if not self._select_option("apt", building_name):
            logger.error("단지명 선택 실패: %s", building_name)
            return []
        time.sleep(self.SLEEP_AFTER_CLICK)

        # 8. 동 선택 (선택 사항)
        if dong:
            logger.info("동 선택: %s", dong)
            # 동 번호만 추출 (예: "102동" → "102")
            dong_num = re.sub(r"[^\d]", "", dong)
            if dong_num:
                self._select_option("dong", dong_num)
                time.sleep(self.SLEEP_AFTER_CLICK)

        # 9. 호 선택 (선택 사항)
        if ho:
            logger.info("호 선택: %s", ho)
            # 호 번호만 추출 (예: "701호" → "701")
            ho_num = re.sub(r"[^\d]", "", ho)
            if ho_num:
                self._select_option("ho", ho_num)
                time.sleep(self.SLEEP_AFTER_CLICK)

        # 10. 검색 버튼 클릭
        # 검색 버튼: <input type="image" onclick="goPage('1')" class="btn-src3">
        logger.info("검색 버튼 클릭")
        try:
            search_btn = self.driver.find_element(
                By.XPATH, "//input[@type='image' and contains(@onclick, 'goPage')]"
            )
            search_btn.click()
        except NoSuchElementException:
            # 대체: class="btn-src3" 또는 alt="검색"
            try:
                search_btn = self.driver.find_element(
                    By.XPATH, "//input[@class='btn-src3'] | //input[@alt='검색']"
                )
                search_btn.click()
            except NoSuchElementException:
                logger.error("검색 버튼을 찾을 수 없음")
                return []

        # 결과 로딩 대기
        time.sleep(2)

        # 11. 결과 테이블 파싱
        return self._parse_result_table()

    def _parse_result_table(self) -> list[ApartmentPriceResult]:
        """결과 테이블(tbody#dataList)을 파싱한다.

        Input:
            없음

        Output:
            list[ApartmentPriceResult]: 파싱된 결과 목록

        Exception:
            없음 (내부에서 catch)

        Description:
            - 테이블 컬럼: 공시기준일, 단지명, 동, 호, 전용면적(㎡), 공시가격(원)
        """
        results: list[ApartmentPriceResult] = []

        try:
            # tbody#dataList 대기
            self.wait.until(EC.presence_of_element_located((By.ID, "dataList")))

            tbody = self.driver.find_element(By.ID, "dataList")
            rows = tbody.find_elements(By.TAG_NAME, "tr")

            for row in rows:
                try:
                    cols = row.find_elements(By.TAG_NAME, "td")
                    if len(cols) < 6:
                        continue

                    result = ApartmentPriceResult(
                        notice_date=cols[0].text.strip(),
                        apt_name=cols[1].text.strip(),
                        dong=cols[2].text.strip(),
                        ho=cols[3].text.strip(),
                        exclusive_area=self._parse_area(cols[4].text),
                        price=self._parse_price(cols[5].text),
                    )
                    results.append(result)
                    logger.debug(
                        "결과 파싱: %s %s동 %s호 → %d원",
                        result.apt_name,
                        result.dong,
                        result.ho,
                        result.price,
                    )
                except (ValueError, IndexError) as e:
                    logger.warning("행 파싱 실패: %s", e)
                    continue

        except TimeoutException:
            logger.warning("결과 테이블 로딩 타임아웃")
        except NoSuchElementException:
            logger.warning("결과 테이블 없음 (검색 결과 없음)")

        logger.info("총 %d건 조회", len(results))
        return results


if __name__ == "__main__":
    # 수동 테스트용
    logging.basicConfig(level=logging.INFO)
    bot = RealtyPriceSeleniumBot(headless=False)
    results = bot.search(
        sido="서울특별시",
        sigungu="강남구",
        road_address="서울특별시 강남구 도곡로 407",
        building_name="도곡푸르지오",
        dong="102",
        ho="701",
    )
    for r in results:
        print(f"{r.apt_name} {r.dong}동 {r.ho}호: {r.price:,}원 ({r.exclusive_area}㎡)")
