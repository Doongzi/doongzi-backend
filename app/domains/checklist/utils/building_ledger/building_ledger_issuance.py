"""세움터(eais.go.kr) 건축물대장 자동 발급 봇.

세움터 사이트에서 주소를 입력하여 건축물대장 PDF를 자동으로 발급한다.
registry_issuance.py(IROS 등기부등본 발급)와 동일한 패턴으로 구현한다.
"""

import logging
import os
import shutil
import time
from collections.abc import Callable

from dotenv import find_dotenv, load_dotenv
from selenium import webdriver

load_dotenv(find_dotenv(".env.local"))
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

EAIS_URL = "https://www.eais.go.kr/"

# Sleep 시간 상수 (초)
SLEEP_INPUT = 0.3
SLEEP_CLICK = 1
SLEEP_PAGE_LOAD = 3
SLEEP_PAGE_TRANSITION = 4


class BuildingLedgerBot:
    """세움터 건축물대장 자동 발급 봇."""

    def __init__(self, headless: bool = False) -> None:
        """봇을 초기화한다.

        Input:
            headless (bool): 브라우저 헤드리스 모드 여부 (기본값: False, 개발 중 화면 확인용)

        Output:
            None

        Exception:
            WebDriverException: ChromeDriver 설치/실행에 실패한 경우 발생

        Description:
            - 세션별 디버그 출력 디렉토리와 로거를 생성한다.
            - ChromeDriver를 자동 설치하고 브라우저를 실행한다.
            - 현재 코드 스냅샷을 세션 디렉토리에 복사한다.
        """
        self.timestamp = time.strftime("%Y%m%d_%H%M%S")
        self.session_dir = os.path.join(
            os.path.dirname(__file__),
            "../../../../../automatic_issuance_test/debug_outputs",
            f"building_ledger_{self.timestamp}",
        )
        os.makedirs(self.session_dir, exist_ok=True)

        # 로거 설정
        self.logger = logging.getLogger(f"BuildingLedgerBot_{self.timestamp}")
        self.logger.setLevel(logging.INFO)

        log_file = os.path.join(self.session_dir, "automation.log")
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        console_handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        file_handler.setFormatter(formatter)
        console_handler.setFormatter(formatter)
        self.logger.addHandler(file_handler)
        self.logger.addHandler(console_handler)

        self.logger.info("세션 시작: %s", self.session_dir)
        shutil.copy(__file__, os.path.join(self.session_dir, "code_snapshot.py"))

        options = Options()
        if headless:
            options.add_argument("--headless=new")
        options.add_argument("--incognito")  # 쿠키 없이 시작 → 항상 동일한 로그인 흐름 보장
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        # 봇 감지 우회: navigator.webdriver 노출 방지
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)
        # PDF 자동 다운로드 (브라우저 뷰어 없이 바로 저장)
        options.add_experimental_option("prefs", {
            "download.default_directory": os.path.abspath(self.session_dir),
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
            "plugins.always_open_pdf_externally": True,
            "safebrowsing.enabled": True,
        })

        self.driver = webdriver.Chrome(
            service=Service(ChromeDriverManager().install()), options=options
        )
        # CDP로 navigator.webdriver 제거
        self.driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
        )
        self.wait = WebDriverWait(self.driver, 20)

    def save_screenshot(self, step_name: str) -> None:
        """현재 페이지 스크린샷(PNG)과 HTML을 저장한다.

        Input:
            step_name (str): 파일명에 사용할 단계 이름

        Output:
            None

        Exception:
            없음
        """
        base = os.path.join(self.session_dir, step_name)
        self.driver.save_screenshot(f"{base}.png")
        with open(f"{base}.html", "w", encoding="utf-8") as f:
            f.write(self.driver.page_source)
        self.logger.info("스크린샷 저장: %s", step_name)

    def smart_click(self, element: WebElement, name: str) -> bool:
        """일반 클릭 → ActionChains 순으로 시도하여 요소를 클릭한다.

        Input:
            element (WebElement): 클릭할 요소
            name (str): 로그에 표시할 요소 이름

        Output:
            bool: 클릭 성공 여부

        Exception:
            없음 (내부에서 모두 처리)
        """
        for strategy_name, action in [
            ("일반 클릭", lambda e: e.click()),
            ("ActionChains", lambda e: ActionChains(self.driver).move_to_element(e).click().perform()),
        ]:
            try:
                action(element)
                self.logger.info("클릭 성공: %s → %s", name, strategy_name)
                return True
            except Exception as e:
                self.logger.debug("클릭 실패: %s → %s: %s", name, strategy_name, e)
        self.logger.error("모든 클릭 전략 실패: %s", name)
        return False

    def run_step(
        self,
        step_num: int,
        step_name: str,
        action_fn: Callable[[], None],
        verify_fn: Callable[[], bool] | None = None,
        verify_msg: str = "",
    ) -> bool:
        """자동화 단계를 실행하고 결과를 검증한다.

        Input:
            step_num (int): 단계 번호
            step_name (str): 단계 이름 (스크린샷 파일명에 사용)
            action_fn (Callable[[], None]): 실행할 동작 함수
            verify_fn (Callable[[], bool] | None): 검증 함수 (None이면 생략)
            verify_msg (str): 검증 성공/실패 시 출력할 메시지

        Output:
            bool: 단계 성공 여부

        Exception:
            없음 (내부에서 모두 처리)
        """
        self.logger.info("=== Step %d 시작: %s ===", step_num, step_name)
        try:
            action_fn()
        except Exception as e:
            self.logger.error("Step %d 예외[%s]: %s - %s", step_num, type(e).__name__, step_name, e)
            self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
            return False

        if verify_fn and not verify_fn():
            self.logger.error("Step %d 검증 실패: %s", step_num, verify_msg)
            self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
            return False

        self.logger.info("Step %d 완료: %s", step_num, step_name)
        self.save_screenshot(f"step{step_num}_{step_name}")
        return True

    def run(self, address: str) -> bool:
        """세움터에서 건축물대장를 발급한다.

        Input:
            address (str): 발급할 건물 주소

        Output:
            bool: 발급 성공 여부

        Exception:
            없음 (내부에서 모두 처리)

        Description:
            - 세움터 접속 → 주소 검색 → 건물 선택 → PDF 발급 순으로 진행한다.
            - 각 단계 실패 시 즉시 False를 반환한다.
        """
        self.logger.info("===== 건축물대장 발급 시작 - 주소: %s =====", address)

        # 1단계: 세움터 접속
        def step1():
            self.driver.get(EAIS_URL)
            time.sleep(SLEEP_PAGE_LOAD)

        if not self.run_step(
            1, "main_page", step1,
            lambda: "eais.go.kr" in self.driver.current_url,
            "세움터 URL 확인",
        ):
            return False

        # 2단계: 인증 페이지로 이동
        # Nuxt.js SPA 특성상 headless에서 메인 버튼 클릭이 불가 → 직접 URL 이동
        # (메인 방문으로 쿠키/세션 세팅 후 이동하므로 실 사용자 흐름과 동일)
        AUTH_URL = "https://www.eais.go.kr/moct/bci/aza01/BCIAZA01F02?returnUrl=%2Fbci%2FBCIAAA02L01"

        def step2():
            self.driver.get(AUTH_URL)
            time.sleep(SLEEP_PAGE_LOAD)

        if not self.run_step(
            2, "auth_page", step2,
            lambda: "aza01" in self.driver.current_url or "BCIAAA02" in self.driver.current_url,
            "인증 페이지 이동 확인",
        ):
            return False

        # 3단계: 회원 발급(기본 선택) 상태에서 '로그인 하기' 클릭 → 정부 SSO 페이지 이동
        def step3():
            login_btn = self.wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, "//*[contains(text(), '로그인 하기')]")
                )
            )
            self.driver.execute_script("arguments[0].click();", login_btn)
            self.logger.info("로그인 하기 버튼 클릭")
            time.sleep(SLEEP_PAGE_LOAD)
            self.logger.info("클릭 후 URL: %s", self.driver.current_url)

        if not self.run_step(
            3, "sso_page", step3,
            lambda: "awp" in self.driver.current_url,
            "정부 SSO 페이지 이동 확인",
        ):
            return False

        # 4단계: '아이디 로그인' 선택 → ID/PW 입력 후 로그인
        def step4():
            # SPA 렌더링 대기
            time.sleep(SLEEP_PAGE_TRANSITION)
            id_login_btn = self.wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, "//*[contains(., '아이디 로그인') and not(*[contains(., '아이디 로그인')])]")
                )
            )
            self.driver.execute_script("arguments[0].click();", id_login_btn)
            self.logger.info("아이디 로그인 선택")
            time.sleep(SLEEP_PAGE_LOAD)
            self.logger.info("아이디 로그인 클릭 후 URL: %s", self.driver.current_url)

        if not self.run_step(
            4, "id_login_page", step4,
            lambda: len(self.driver.find_elements(By.XPATH, "//input[@type='password']")) > 0,
            "아이디/비밀번호 입력 폼 확인",
        ):
            return False

        # 5단계: ID/PW 입력 후 로그인 제출
        # 환경변수: EAIS_ID, EAIS_PASSWORD
        def step5():
            eais_id = os.environ.get("EAIS_ID")
            eais_pw = os.environ.get("EAIS_PASSWORD")
            if not eais_id or not eais_pw:
                raise ValueError("환경변수 EAIS_ID 또는 EAIS_PASSWORD가 설정되지 않았습니다.")

            # Vue.js v-model 반응성을 제대로 트리거하는 입력 헬퍼
            def vue_set_value(element: WebElement, value: str) -> None:
                """nativeInputValueSetter + input/change 이벤트로 Vue 반응성 트리거."""
                self.driver.execute_script(
                    """
                    var el = arguments[0];
                    var val = arguments[1];
                    var setter = Object.getOwnPropertyDescriptor(
                        window.HTMLInputElement.prototype, 'value'
                    ).set;
                    setter.call(el, val);
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                    """,
                    element,
                    value,
                )

            # ID 입력 (id="membId" 로 직접 지정)
            id_input = self.wait.until(
                EC.presence_of_element_located((By.ID, "membId"))
            )
            id_input.click()
            id_input.clear()
            vue_set_value(id_input, eais_id)
            self.logger.info("ID 입력 완료 (입력값: %s)", id_input.get_attribute("value"))

            # PW 입력 (id="pwd" 로 직접 지정)
            pw_input = self.driver.find_element(By.ID, "pwd")
            pw_input.click()
            pw_input.clear()
            vue_set_value(pw_input, eais_pw)
            pw_val = pw_input.get_attribute("value")
            self.logger.info("PW 입력 완료 (길이: %d)", len(pw_val) if pw_val else 0)
            time.sleep(SLEEP_INPUT)

            # 클릭 전 스크린샷
            self.save_screenshot("step5_before_submit")

            # 로그인 버튼 클릭 (class="login-btn" 으로 폼 버튼만 정확히 지정)
            # XPath '로그인' 텍스트 검색 시 헤더의 로그인 버튼이 먼저 잡힐 수 있어 class로 특정
            submit_btn = self.wait.until(
                EC.element_to_be_clickable(
                    (By.XPATH, "//button[contains(@class,'login-btn')]")
                )
            )
            self.logger.info("로그인 버튼 class: %s, text: %s", submit_btn.get_attribute("class"), submit_btn.text)
            submit_btn.click()
            self.logger.info("로그인 제출")
            time.sleep(SLEEP_PAGE_TRANSITION)
            self.logger.info("로그인 후 URL: %s", self.driver.current_url)

            # 에러 메시지 확인
            error_elements = self.driver.find_elements(
                By.XPATH,
                "//*[contains(@class,'error') or contains(@class,'alert') or contains(@class,'msg')]"
                "[string-length(normalize-space(.)) > 0]",
            )
            for el in error_elements[:3]:
                text = el.text.strip()
                if text:
                    self.logger.warning("페이지 메시지: %s", text)

        if not self.run_step(
            5, "after_login", step5,
            lambda: "awp" not in self.driver.current_url,
            "로그인 완료 후 발급 페이지 이동 확인",
        ):
            return False

        # 6단계: '건축물대장발급' SPA 메뉴 클릭 (href="javascript:void(0)", title="건축물대장발급")
        def step6():
            # 메뉴가 hover에 의존하는 경우에 대비해 JS로 직접 클릭
            menu_link = self.wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, "//a[@title='건축물대장발급' or @tabindex='122']")
                )
            )
            self.logger.info(
                "건축물대장발급 메뉴 발견: title=%s | tabindex=%s | visible=%s",
                menu_link.get_attribute("title"),
                menu_link.get_attribute("tabindex"),
                menu_link.is_displayed(),
            )
            self.driver.execute_script("arguments[0].click();", menu_link)
            # SPA 렌더링 대기: 단순 sleep 대신 발급 폼 특유 버튼(btnAddrSrch)이 나타날 때까지 대기
            self.wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, "//button[contains(@class,'btnAddrSrch')]")
                )
            )
            self.logger.info("건축물대장발급 폼 렌더링 완료 URL: %s", self.driver.current_url)

        if not self.run_step(
            6, "ledger_page", step6,
            lambda: "eais.go.kr" in self.driver.current_url,
            "건축물대장 발급 페이지 접근 확인",
        ):
            return False

        # 7단계: 도로명주소 팝업 열기 → id=keyword 입력 → 검색
        # btnAddrSrch 클릭 시 inline 팝업이 열리며 id=keyword input이 interactable 해짐
        def step7():
            addr_btn = self.wait.until(
                EC.element_to_be_clickable(
                    (By.XPATH, "//button[contains(@class,'btnAddrSrch')]")
                )
            )
            self.logger.info("도로명주소 팝업 열기: class=%s", addr_btn.get_attribute("class"))
            self.driver.execute_script("arguments[0].click();", addr_btn)
            time.sleep(SLEEP_PAGE_LOAD)

            # 팝업 내 keyword input (id=keyword) 이 clickable 해질 때까지 대기
            keyword_input = self.wait.until(
                EC.element_to_be_clickable((By.ID, "keyword"))
            )
            self.logger.info(
                "keyword 입력 필드 준비: id=%s | placeholder=%s",
                keyword_input.get_attribute("id"), keyword_input.get_attribute("placeholder"),
            )
            keyword_input.click()
            keyword_input.clear()
            # 도로명 + 번지만 입력 (예: '봉은사로 524')
            road_name = " ".join(address.split()[-2:])
            keyword_input.send_keys(road_name)
            self.logger.info("주소 입력: %s", road_name)
            time.sleep(SLEEP_INPUT)

            # 팝업 내 '조회하기' 버튼 클릭
            # popAddrSearch 내 btnNormal 버튼 — 메인폼의 btnLarge '조회하기'와 구분
            popup_search_btn = self.wait.until(
                EC.element_to_be_clickable((
                    By.XPATH,
                    "//div[contains(@class,'popAddrSearch')]//button[contains(@class,'btnNormal')]"
                    "|//button[@title='조회하기' and contains(@class,'btnNormal')]",
                ))
            )
            self.logger.info("팝업 검색 버튼: '%s' class=%s", popup_search_btn.text.strip(), popup_search_btn.get_attribute("class"))
            self.driver.execute_script("arguments[0].click();", popup_search_btn)
            time.sleep(SLEEP_PAGE_LOAD)

            # 검색 결과 목록 로깅
            results = self.driver.find_elements(
                By.XPATH,
                "//ul[contains(@class,'result')]//li | //div[contains(@class,'search_list')]//li",
            )
            self.logger.info("팝업 검색 결과 수: %d", len(results))
            for i, r in enumerate(results[:5]):
                self.logger.info("  결과[%d]: %s", i, r.text.strip()[:80])

        if not self.run_step(
            7, "addr_popup_search", step7,
            None,
            "",
        ):
            return False

        # 8단계: addrList 내 '선택' 버튼 클릭 → 주소 선택 완료
        # HTML 구조: div.addrList > ul > li > button('선택')
        def step8():
            select_btn = self.wait.until(
                EC.element_to_be_clickable((
                    By.XPATH,
                    "//div[contains(@class,'addrList')]//button[normalize-space(text())='선택']",
                ))
            )
            result_text = select_btn.find_element(By.XPATH, "..").text.strip()
            self.logger.info("주소 선택 항목: %s", result_text[:100])
            self.driver.execute_script("arguments[0].click();", select_btn)
            self.logger.info("선택 버튼 클릭 완료")
            time.sleep(SLEEP_PAGE_LOAD)

            # 팝업이 닫혔는지 확인 (display:none)
            popups = self.driver.find_elements(
                By.XPATH, "//div[contains(@class,'popAddrSearch') and contains(@style,'block')]"
            )
            self.logger.info("팝업 여전히 열려있음: %s", len(popups) > 0)

            # complaintSelTab 건수 로깅
            tab_items = self.driver.find_elements(
                By.XPATH, "//ul[contains(@class,'complaintSelTab')]//li"
            )
            self.logger.info("건축물대장 종류 탭 수: %d", len(tab_items))
            for tab in tab_items:
                self.logger.info("  탭: %s", tab.text.strip()[:50])

        if not self.run_step(
            8, "addr_selected", step8,
            None,
            "",
        ):
            return False

        # 9단계: 건축물대장 종류 탭 선택 → 건물 목록 확인
        def step9():
            self.save_screenshot("step9_before_tab")
            # 건수(em)가 0 이상인 첫 번째 탭 클릭
            tab_items = self.driver.find_elements(
                By.XPATH, "//ul[contains(@class,'complaintSelTab')]//li"
            )
            self.logger.info("종류 탭 수: %d", len(tab_items))
            selected = False
            for tab in tab_items:
                tab_text = tab.text.strip()
                self.logger.info("  탭 텍스트: %s", tab_text)
                # 건수가 0이 아닌 탭 선택 (숫자만 추출)
                import re as _re
                nums = _re.findall(r'\d+', tab_text)
                if nums and int(nums[0]) > 0:
                    self.driver.execute_script("arguments[0].click();", tab)
                    self.logger.info("탭 선택: %s", tab_text)
                    selected = True
                    break
            if not selected:
                self.logger.info("모든 탭 건수 0 → 첫 번째 탭 클릭")
                if tab_items:
                    self.driver.execute_script("arguments[0].click();", tab_items[0])
            time.sleep(SLEEP_PAGE_LOAD)

            # ag-grid 건물 목록 로깅
            self.save_screenshot("step9_building_list")
            building_rows = self.driver.find_elements(
                By.CSS_SELECTOR, ".ag-row[role='row']"
            )
            self.logger.info("ag-grid 건물 행 수: %d", len(building_rows))
            for i, row in enumerate(building_rows[:5]):
                self.logger.info("  건물[%d]: %s", i, row.text.strip()[:100])

            # '신청 추가 확인' 버튼 클릭 → complaintList에 건물 추가 → btnSubmit 활성화
            add_cart_btn = self.wait.until(
                EC.element_to_be_clickable(
                    (By.XPATH, "//button[contains(@class,'btnAddCart')]")
                )
            )
            self.logger.info("신청 추가 버튼: '%s' class=%s", add_cart_btn.text.strip(), add_cart_btn.get_attribute("class"))
            self.driver.execute_script("arguments[0].click();", add_cart_btn)
            self.logger.info("신청 추가 완료")
            time.sleep(SLEEP_CLICK)

        if not self.run_step(
            9, "building_type_selected", step9,
            None,
            "",
        ):
            return False

        # 10단계: 발급 신청 버튼 클릭 → PDF 저장
        # HTML: button.btnSubmit '건축물대장 발급 신청' (초기 display:none → 건물 선택 후 표시)
        def step10():
            # 발급 신청 버튼이 visible 해질 때까지 대기
            issue_btn = self.wait.until(
                EC.element_to_be_clickable((
                    By.XPATH,
                    "//button[contains(@class,'btnSubmit') and contains(text(),'발급')]"
                    "|//button[contains(text(),'발급 신청') or contains(text(),'발급신청')]",
                ))
            )
            self.logger.info("발급 버튼: '%s' class=%s", issue_btn.text.strip(), issue_btn.get_attribute("class"))
            self.save_screenshot("step10_before_issue")
            self.driver.execute_script("arguments[0].click();", issue_btn)
            time.sleep(SLEEP_PAGE_TRANSITION)

            # 새 창(발급 팝업)이 열렸는지 확인
            handles = self.driver.window_handles
            self.logger.info("발급 후 창 수: %d", len(handles))
            if len(handles) > 1:
                self.driver.switch_to.window(handles[-1])
                self.logger.info("발급 팝업 URL: %s", self.driver.current_url)
                time.sleep(SLEEP_PAGE_LOAD)
                confirm_btns = self.driver.find_elements(
                    By.XPATH,
                    "//button[contains(text(),'발급') or contains(text(),'확인') or contains(text(),'출력')]",
                )
                self.logger.info("팝업 버튼 목록:")
                for btn in confirm_btns[:5]:
                    self.logger.info("  '%s' class=%s", btn.text.strip(), btn.get_attribute("class"))
                if confirm_btns:
                    self.driver.execute_script("arguments[0].click();", confirm_btns[0])
                    time.sleep(SLEEP_PAGE_TRANSITION)

        if not self.run_step(
            10, "ledger_issued", step10,
            None,
            "",
        ):
            return False

        self.logger.info("===== 건축물대장 발급 완료 =====")
        return True

    def quit(self) -> None:
        """브라우저를 종료한다."""
        self.driver.quit()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    bot = BuildingLedgerBot(headless=True)
    try:
        bot.run("서울특별시 강남구 봉은사로 524")
    finally:
        input("브라우저 확인 후 Enter 키를 누르면 종료합니다...")
        bot.quit()
