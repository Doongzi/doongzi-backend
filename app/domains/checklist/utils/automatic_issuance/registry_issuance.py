import logging
import os
import re
import shutil
import time
from collections.abc import Callable

from dotenv import find_dotenv, load_dotenv
from selenium import webdriver
from selenium.common.exceptions import TimeoutException, UnexpectedAlertPresentException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

load_dotenv(find_dotenv(".env.local"))


class DuplicatePaymentError(Exception):
    """
    IROS 결제 단계에서 '중복결제 확인' 팝업이 감지된 경우 발생합니다.

    해당 주소에 대한 등기부등본이 이미 발급된 이력이 있습니다.
    호출 측에서 DB/S3에 저장된 기존 PDF URL을 사용자에게 반환하도록 처리해야 합니다.
    """


class SimpleIrosBot:
    # IROS 요소 ID 상수
    SRCH_GRID = "mf_wfm_potal_main_wfm_content_grd_smpl_srch_rslt"
    SRCH_CB_ID = f"G_{SRCH_GRID}___checkbox_chk_sel_0"
    LOC_GRID = "mf_wfm_potal_main_wfm_content_grd_loc_srch_rslt"
    LOC_CB_ID = f"G_{LOC_GRID}___checkbox_chk_sel_0"
    CHECKBOX_JDGB = "mf_wfm_potal_main_wfm_content_chk_rgs_mttr_cls_input_0"
    CHECKBOX_TRADE = "mf_wfm_potal_main_wfm_content_chk_rgs_mttr_cls_input_1"
    PROP_GRID_ID = "mf_wfm_potal_main_wfm_content_wq_uuid_9553"
    BTN_AREA_ID = "mf_wfm_potal_main_wfm_content_grp_bottom_btn"

    # XPath 상수
    XPATH_ADDRESS_INPUT = "//input[@placeholder='지번 또는 도로명 주소 입력']"

    # Sleep 시간 상수 (초)
    SLEEP_INPUT = 0.3  # 입력 필드 조작 후 대기
    SLEEP_CLICK = 1  # 클릭 후 대기
    SLEEP_SCROLL = 2  # 스크롤 후 대기
    SLEEP_PAGE_LOAD = 3  # 페이지 초기 로딩 대기
    SLEEP_PAGE_TRANSITION = 4  # 페이지 전환 후 대기
    SLEEP_GRID_RENDER = 5  # 그리드 렌더링 대기
    SLEEP_POPUP = 5  # 팝업 등장/닫힘 대기

    # Step9 체크박스/팝업 처리 상수
    STEP9_MAX_ROW_RETRIES = 120
    STEP9_DEFER_100_RETRY_THRESHOLD = 10
    STEP9_DEFER_REVISIT_ROUNDS = 6
    STEP9_POPUP_CAPTURE_INTERVAL = 10
    STEP9_GRID_SCROLL_DELTA = 50
    STEP9_CHECK_RESULT_TIMEOUT = 2.5
    STEP9_SCROLL_TOP_SETTLE_RETRIES = 3
    STEP9_MAX_ROW_FOCUS_SCROLLS = 80
    STEP9_DEFER_NONE_RETRY_THRESHOLD = 6
    STEP9_MISSING_CB_RETRY_THRESHOLD = 6
    STEP9_RETRY_PROGRESS_LOG_INTERVAL = 3

    def __init__(self, headless: bool = True) -> None:
        """
        IROS 자동화 봇을 초기화합니다.

        Input:
            headless (bool): 브라우저 헤드리스 모드 여부 (기본값: True)

        Output:
            None

        Exception:
            WebDriverException: ChromeDriver 설치/실행에 실패한 경우 발생

        Description:
            - 세션별 디버그 출력 디렉토리와 로거를 생성합니다.
            - ChromeDriver를 자동 설치하고 브라우저를 실행합니다.
            - 현재 코드 스냅샷을 세션 디렉토리에 복사합니다.
        """
        self.timestamp = time.strftime("%Y%m%d_%H%M%S")
        _script_dir = os.path.dirname(os.path.abspath(__file__))
        self.session_dir = os.path.join(
            _script_dir, f"debug_outputs/simple_run_{self.timestamp}"
        )
        os.makedirs(self.session_dir, exist_ok=True)

        # 로거 설정
        self.logger = logging.getLogger(f"IrosBot_{self.timestamp}")
        self.logger.setLevel(logging.INFO)

        # 파일 핸들러 - 세션별 로그 파일
        log_file = os.path.join(self.session_dir, "automation.log")
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(logging.INFO)

        # 콘솔 핸들러
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)

        # 포맷 설정
        formatter = logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        file_handler.setFormatter(formatter)
        console_handler.setFormatter(formatter)
        self.logger.addHandler(file_handler)
        self.logger.addHandler(console_handler)

        self.logger.info(f"세션 시작: {self.session_dir}")

        # 코드 스냅샷 저장
        shutil.copy(__file__, os.path.join(self.session_dir, "code_snapshot.py"))

        options = Options()
        if headless:
            options.add_argument("--headless=new")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")

        self.driver = webdriver.Chrome(
            service=Service(ChromeDriverManager().install()), options=options
        )
        self.wait = WebDriverWait(self.driver, 20)

    def save_screenshot(self, step_name: str) -> None:
        """
        현재 페이지의 스크린샷(PNG)과 HTML 소스를 저장합니다.

        Input:
            step_name (str): 파일명에 사용할 단계 이름

        Output:
            None

        Exception:
            WebDriverException: 스크린샷 캡처에 실패한 경우 발생

        Description:
            - {session_dir}/{step_name}.png, {session_dir}/{step_name}.html로 저장됩니다.
        """
        base_path = os.path.join(self.session_dir, step_name)
        self.driver.save_screenshot(f"{base_path}.png")
        with open(f"{base_path}.html", "w", encoding="utf-8") as f:
            f.write(self.driver.page_source)
        self.logger.info(f"스크린샷 저장: {step_name}")

    def find_visible(self, xpath: str) -> WebElement | None:
        """
        XPath에 매칭되는 요소 중 화면에 표시된 첫 번째 요소를 반환합니다.

        Input:
            xpath (str): 검색할 XPath 표현식

        Output:
            WebElement | None: 표시된 첫 번째 요소, 없으면 None

        Exception:
            없음

        Description:
            - find_elements로 전체 매칭 후 is_displayed()로 필터링합니다.
            - WebSquare 기반 IROS에서 숨겨진 중복 요소를 걸러내기 위한 유틸입니다.
        """
        elements = self.driver.find_elements(By.XPATH, xpath)
        for el in elements:
            if el.is_displayed():
                return el
        return None

    def smart_click(self, element: WebElement, element_name: str) -> bool:
        """
        다양한 클릭 전략을 순차적으로 시도하여 요소를 클릭합니다.

        Input:
            element (WebElement): 클릭할 대상 요소
            element_name (str): 로그에 표시할 요소 이름

        Output:
            bool: 클릭 성공 여부

        Exception:
            없음 (내부에서 모두 처리)

        Description:
            - 일반 클릭 → ActionChains 순으로 시도합니다.
            - 첫 번째 성공한 전략에서 즉시 반환합니다.
        """
        strategies = [
            ("일반 클릭", lambda e: e.click()),
            (
                "ActionChains",
                lambda e: (
                    ActionChains(self.driver).move_to_element(e).click().perform()
                ),
            ),
        ]

        for strategy_name, action in strategies:
            try:
                action(element)
                self.logger.info(f"클릭 성공: {element_name} -> {strategy_name}")
                return True
            except Exception as e:
                self.logger.debug(
                    f"클릭 전략 실패: {element_name} -> {strategy_name}: {str(e)}"
                )
                continue

        self.logger.error(f"모든 클릭 전략 실패: {element_name}")
        return False

    def click_by_text(
        self, text: str, tag: str = "*", element_name: str | None = None
    ) -> bool:
        """
        텍스트를 포함하는 요소를 찾아 클릭합니다.

        Input:
            text (str): 찾을 텍스트 내용
            tag (str): HTML 태그 필터 (기본값: "*")
            element_name (str | None): 로그에 표시할 요소 이름 (None이면 텍스트로 대체)

        Output:
            bool: 클릭 성공 여부

        Exception:
            없음 (내부에서 모두 처리)

        Description:
            - XPath contains(text())로 요소를 탐색하고 smart_click으로 클릭합니다.
            - WebDriverWait 타임아웃(20초) 내에 요소를 찾지 못하면 False를 반환합니다.
        """
        name = element_name or f"텍스트 '{text}'"
        try:
            element = self.wait.until(
                EC.presence_of_element_located(
                    (By.XPATH, f"//{tag}[contains(text(), '{text}')]")
                )
            )
            self.logger.info(f"텍스트 요소 발견: {name}")
            return self.smart_click(element, name)
        except TimeoutException:
            self.logger.error(f"텍스트 요소 찾기 실패(타임아웃): {name}")
            return False
        except Exception as e:
            self.logger.error(f"텍스트 요소 찾기 실패: {name} - {str(e)}")
            return False

    def click_by_id(self, element_id: str, element_name: str | None = None) -> bool:
        """
        요소 ID로 찾아 클릭합니다.

        Input:
            element_id (str): 찾을 요소의 HTML ID
            element_name (str | None): 로그에 표시할 요소 이름 (None이면 ID로 대체)

        Output:
            bool: 클릭 성공 여부

        Exception:
            없음 (내부에서 모두 처리)

        Description:
            - By.ID로 요소를 탐색하고 smart_click으로 클릭합니다.
            - WebDriverWait 타임아웃(20초) 내에 요소를 찾지 못하면 False를 반환합니다.
        """
        name = element_name or f"ID '{element_id}'"
        try:
            element = self.wait.until(
                EC.presence_of_element_located((By.ID, element_id))
            )
            self.logger.info(f"ID 요소 발견: {name}")
            return self.smart_click(element, name)
        except TimeoutException:
            self.logger.error(f"ID 요소 찾기 실패(타임아웃): {name}")
            return False
        except Exception as e:
            self.logger.error(f"ID 요소 찾기 실패: {name} - {str(e)}")
            return False

    def wait_for_loading(self, timeout: int = 60) -> None:
        """
        IROS 로딩 바(___processbar2)가 사라질 때까지 대기합니다.

        Input:
            timeout (int): 최대 대기 시간(초) (기본값: 60)

        Output:
            None

        Exception:
            없음 (타임아웃 시에도 정상 종료)

        Description:
            - "처리 중입니다" 다이얼로그(___processbar2)가 사라질 때까지 대기합니다.
            - 검색/페이지 전환 등 서버 응답이 느릴 수 있으므로 기본 60초로 설정합니다.
        """
        try:
            WebDriverWait(self.driver, timeout).until(
                EC.invisibility_of_element_located((By.ID, "___processbar2"))
            )
        except Exception:
            pass

    def wait_for_grid_ready(self, grid_id: str, timeout: int = 10) -> bool:
        """
        WebSquare 그리드의 데이터 행 렌더링 완료를 대기합니다.

        Input:
            grid_id (str): WebSquare 그리드 ID
            timeout (int): 최대 대기 시간(초) (기본값: 10)

        Output:
            bool: 그리드 렌더링 완료 여부

        Exception:
            없음

        Description:
            - document.readyState가 complete인지 확인 (페이지 안정화)
            - 그리드의 데이터 행(tr.grid_body_row)이 실제로 DOM에 존재하는지 확인
            - WebSquare의 비동기 렌더링 완료를 명시적으로 체크
        """
        # 1. document.readyState 체크
        try:
            self.logger.info("document.readyState 체크 시작")
            WebDriverWait(self.driver, timeout).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
            self.logger.info("document.readyState = complete")
        except TimeoutException:
            self.logger.warning(f"document.readyState 타임아웃({timeout}초)")
            return False

        # 2. 그리드의 데이터 행이 실제로 존재하는지 체크
        try:
            self.logger.info(f"그리드 {grid_id} 데이터 행 렌더링 대기 시작")
            WebDriverWait(self.driver, timeout).until(
                lambda d: (
                    len(
                        d.find_elements(
                            By.CSS_SELECTOR, f"#{grid_id} tbody tr.grid_body_row"
                        )
                    )
                    > 0
                )
            )
            row_count = len(
                self.driver.find_elements(
                    By.CSS_SELECTOR, f"#{grid_id} tbody tr.grid_body_row"
                )
            )
            self.logger.info(f"그리드 렌더링 완료 - {row_count}개 행 확인")
            return True
        except TimeoutException:
            self.logger.warning(f"그리드 {grid_id} 렌더링 타임아웃({timeout}초)")
            return False

    def click_next_button(self) -> bool:
        """
        페이지 하단의 '다음' 버튼을 클릭합니다.

        Input:
            없음

        Output:
            bool: 클릭 성공 여부

        Exception:
            없음

        Description:
            - 페이지에 여러 '다음' 버튼이 있을 경우 마지막 버튼을 클릭합니다.
        """
        next_btns = self.driver.find_elements(
            By.XPATH,
            "//a[contains(@class, 'btn') and contains(@class, 'solid') and contains(text(), '다음')]",
        )
        if next_btns:
            return self.smart_click(next_btns[-1], "'다음' 버튼")
        return False

    def element_exists(self, by: str, value: str) -> bool:
        """
        요소가 DOM에 존재하는지 확인합니다.

        Input:
            by (str): 검색 방식 (By.XPATH, By.ID 등)
            value (str): 검색 값

        Output:
            bool: 요소가 존재하면 True, 없으면 False

        Exception:
            없음

        Description:
            - find_elements 길이를 체크하여 존재 여부를 반환합니다.
        """
        return len(self.driver.find_elements(by, value)) > 0

    def verify_checkbox_selected(self, checkbox_id: str) -> bool:
        """
        체크박스 선택 상태를 확인합니다.

        Input:
            checkbox_id (str): 체크박스 요소의 ID

        Output:
            bool: 선택된 경우 True, 아니면 False

        Exception:
            없음

        Description:
            - is_selected()와 checked 속성을 모두 확인합니다.
            - WebSquare에서 is_selected()가 동작하지 않을 수 있어 checked 속성도 체크합니다.
        """
        cb = self.driver.find_elements(By.ID, checkbox_id)
        if cb and cb[0].is_selected():
            return True
        if cb and cb[0].get_attribute("checked"):
            return True
        return False

    def _is_checkbox_checked(self, checkbox: WebElement | None) -> bool:
        """
        체크박스의 실제 선택 상태를 판별합니다.

        WebSquare 환경에서 attribute(checked)와 property(checked)가
        불일치할 수 있어 JS property를 우선 확인합니다.
        """
        if checkbox is None:
            return False

        try:
            if checkbox.is_selected():
                return True
        except Exception:
            pass

        try:
            return bool(
                self.driver.execute_script(
                    "return !!(arguments[0] && arguments[0].checked);", checkbox
                )
            )
        except Exception:
            return False

    def _get_visible_grid_checkboxes(self, grid_id: str) -> list[WebElement]:
        """
        기존 Step9 방식과 동일하게 현재 DOM에 렌더링된 체크박스를 수집합니다.

        참고:
            WebSquare 커스텀 체크 UI에서는 input이 is_displayed=False로
            떨어질 수 있어 display 필터를 걸지 않습니다.
        """
        selector = f"#{grid_id} input.w2grid_embedded_check"
        return self.driver.find_elements(By.CSS_SELECTOR, selector)

    def _get_visible_grid_checkbox(
        self, grid_id: str, visible_index: int
    ) -> WebElement | None:
        """
        현재 뷰포트 기준 인덱스의 체크박스를 반환합니다.
        """
        cbs = self._get_visible_grid_checkboxes(grid_id)
        if visible_index < 0 or visible_index >= len(cbs):
            return None
        return cbs[visible_index]

    def _get_checkbox_row_index(self, checkbox: WebElement | None) -> int | None:
        """
        체크박스의 data-rowindex를 정수로 반환합니다.
        """
        if checkbox is None:
            return None

        try:
            row_idx = checkbox.get_attribute("data-rowindex")
            if row_idx is None or row_idx == "":
                return None
            return int(row_idx)
        except Exception:
            return None

    def _get_visible_grid_rows(self, grid_id: str) -> list[int]:
        """
        현재 뷰포트에 렌더링된 rowindex 목록을 반환합니다.
        """
        rows: list[int] = []
        for cb in self._get_visible_grid_checkboxes(grid_id):
            row_idx = self._get_checkbox_row_index(cb)
            if row_idx is not None:
                rows.append(row_idx)
        return sorted(set(rows))

    def _get_visible_grid_checkbox_by_row(
        self, grid_id: str, row_index: int
    ) -> WebElement | None:
        """
        현재 뷰포트에서 지정 rowindex에 해당하는 체크박스를 반환합니다.
        """
        for cb in self._get_visible_grid_checkboxes(grid_id):
            if self._get_checkbox_row_index(cb) == row_index:
                return cb
        return None

    def _get_active_message_popup(self) -> WebElement | None:
        """
        현재 보이는 message_popup 루트(.w2window) 중 최상단(z-index) 팝업을 반환합니다.
        """
        popups = self.driver.find_elements(
            By.CSS_SELECTOR, "div.w2window.w2popup_window[id*='message_popup']"
        )
        active_popup: WebElement | None = None
        active_z = -1_000_000

        for popup in popups:
            try:
                if not popup.is_displayed():
                    continue

                rect = popup.rect
                if rect.get("width", 0) < 10 or rect.get("height", 0) < 10:
                    continue

                z_index = int(
                    self.driver.execute_script(
                        "const z = window.getComputedStyle(arguments[0]).zIndex;"
                        "const n = parseInt(z, 10);"
                        "return Number.isNaN(n) ? 0 : n;",
                        popup,
                    )
                )
                if z_index >= active_z:
                    active_popup = popup
                    active_z = z_index
            except Exception:
                continue

        return active_popup

    def _extract_popup_text(self, popup: WebElement) -> str:
        """
        message_popup 내부 본문 텍스트를 추출합니다.
        """
        try:
            txt_nodes = popup.find_elements(By.CSS_SELECTOR, "[id*='txt_content']")
            for node in txt_nodes:
                txt = node.text.strip()
                if txt:
                    return txt
        except Exception:
            pass

        try:
            return popup.text.strip()
        except Exception:
            return ""

    def _classify_large_doc_popup(self, popup_text: str) -> str:
        """
        Step 9 관련 팝업 타입을 분류합니다.
        """
        if "100매 이상" in popup_text:
            return "100"
        if "20매 이상" in popup_text or "계속 진행 하시겠습니까" in popup_text:
            return "20"
        if "선택하지 않" in popup_text and "그대로 진행" in popup_text:
            return "missing_selection"
        return "other"

    def _wait_popup_closed(self, popup_id: str, timeout: float = 10.0) -> bool:
        """
        지정 팝업이 닫힐 때까지 대기합니다.
        """
        deadline = time.time() + timeout
        while time.time() < deadline:
            visible = False
            roots = self.driver.find_elements(By.ID, popup_id)
            for root in roots:
                try:
                    if root.is_displayed():
                        visible = True
                        break
                except Exception:
                    continue
            if not visible:
                return True
            time.sleep(0.2)
        return False

    def _click_popup_button(
        self, popup_id: str, button_id_fragments: list[str], button_name: str
    ) -> bool:
        """
        특정 message_popup 루트 내부에서만 버튼을 찾아 클릭합니다.
        """
        roots = self.driver.find_elements(By.ID, popup_id)
        popup_root: WebElement | None = None
        for root in roots:
            try:
                if root.is_displayed():
                    popup_root = root
                    break
            except Exception:
                continue

        if popup_root is None and roots:
            popup_root = roots[0]
        if popup_root is None:
            self.logger.warning(f"{button_name} 버튼 클릭 실패: 팝업 루트 없음 ({popup_id})")
            return False

        for fragment in button_id_fragments:
            try:
                buttons = popup_root.find_elements(
                    By.CSS_SELECTOR, f"a[id*='{fragment}']"
                )
            except Exception:
                continue

            for button in buttons:
                try:
                    if not button.is_displayed():
                        continue
                    if self.smart_click(button, button_name):
                        return True
                except Exception:
                    continue

        self.logger.warning(
            f"{button_name} 버튼 클릭 실패: 후보 버튼 없음 ({popup_id}, {button_id_fragments})"
        )
        return False

    def _save_step9_popup_snapshot(self, popup_type: str, context: str = "") -> None:
        """
        Step9 팝업 디버깅용 스냅샷을 저장합니다.
        """
        try:
            safe_ctx = re.sub(r"[^0-9A-Za-z_]+", "_", context or "ctx")[:80]
            self.save_screenshot(f"step9_{popup_type}_{safe_ctx}")
        except Exception as e:
            self.logger.warning(f"Step9 팝업 스냅샷 저장 실패: {e}")

    def _handle_large_doc_popup(self, context: str = "", capture: bool = False) -> str:
        """
        Step 9에서 발생하는 팝업을 감지하고 처리합니다.

        Returns:
            str: none | 20 | 100 | missing_selection | other
        """
        popup = self._get_active_message_popup()
        if popup is None:
            return "none"

        popup_id = popup.get_attribute("id") or ""
        popup_text = self._extract_popup_text(popup)
        popup_type = self._classify_large_doc_popup(popup_text)
        ctx = f" [{context}]" if context else ""

        if capture and popup_type in ("100", "20", "missing_selection"):
            self._save_step9_popup_snapshot(f"popup_{popup_type}_before", context)

        if popup_type == "100":
            self.logger.info(f"100매↑ 팝업 감지{ctx}: {popup_text}")
            clicked = self._click_popup_button(
                popup_id,
                ["btn_confirm1", "btn_confirm2", "btn_confirm"],
                "100매 확인",
            )
            if clicked:
                if not self._wait_popup_closed(popup_id, timeout=10):
                    self.logger.warning(f"100매 팝업 닫힘 대기 타임아웃: {popup_id}")
                self.wait_for_loading()
            if capture:
                self._save_step9_popup_snapshot(f"popup_{popup_type}_after", context)
            return "100"

        if popup_type == "20":
            self.logger.info(f"20매↑ 팝업 감지{ctx}: {popup_text}")
            clicked = self._click_popup_button(
                popup_id,
                ["btn_yes3", "btn_yes4", "btn_yes"],
                "20매 예",
            )
            if clicked:
                if not self._wait_popup_closed(popup_id, timeout=10):
                    self.logger.warning(f"20매 팝업 닫힘 대기 타임아웃: {popup_id}")
                self.wait_for_loading()
            if capture:
                self._save_step9_popup_snapshot(f"popup_{popup_type}_after", context)
            return "20"

        if popup_type == "missing_selection":
            self.logger.warning(f"선택 누락 팝업 감지{ctx}: {popup_text}")
            # 목표는 '모두 체크'이므로 그대로 진행(예) 대신 아니오로 돌아가 재체크
            self._click_popup_button(
                popup_id,
                ["btn_no3", "btn_cancel3", "btn_no"],
                "누락팝업 아니오",
            )
            self._wait_popup_closed(popup_id, timeout=5)
            self.wait_for_loading()
            if capture:
                self._save_step9_popup_snapshot(f"popup_{popup_type}_after", context)
            return "missing_selection"

        if popup_text:
            self.logger.info(f"Step9 비대상 팝업 감지{ctx}: {popup_text[:120]}")
        return "other"

    def _wait_checkbox_or_popup(
        self, grid_id: str, row_index: int, timeout: float | None = None
    ) -> str:
        """
        체크박스 클릭 후 결과를 기다립니다.

        Returns:
            str: checked | 20 | 100 | missing_selection | other | none
        """
        wait_timeout = timeout or self.STEP9_CHECK_RESULT_TIMEOUT
        deadline = time.time() + wait_timeout

        while time.time() < deadline:
            cb = self._get_visible_grid_checkbox_by_row(grid_id, row_index)
            if self._is_checkbox_checked(cb):
                return "checked"

            popup = self._get_active_message_popup()
            if popup is not None:
                popup_text = self._extract_popup_text(popup)
                return self._classify_large_doc_popup(popup_text)

            time.sleep(0.1)

        return "none"

    def _click_grid_row_until_checked(
        self,
        grid_id: str,
        row_index: int,
        max_retries: int | None = None,
        defer_after_100: int | None = None,
    ) -> str:
        """
        단일 rowindex 체크박스를 처리합니다.

        Returns:
            str: checked | deferred_100 | deferred_none | failed
        """
        retry_limit = max_retries or self.STEP9_MAX_ROW_RETRIES
        defer_limit = defer_after_100 or self.STEP9_DEFER_100_RETRY_THRESHOLD
        hundred_streak = 0
        none_streak = 0
        missing_cb_streak = 0
        click_fail_streak = 0

        self.logger.info(f"Step9 row 처리 시작: grid={grid_id}, row={row_index}")

        for retry in range(retry_limit):
            cb = self._get_visible_grid_checkbox_by_row(grid_id, row_index)
            if cb is None:
                missing_cb_streak += 1
                if retry == 0 or retry % self.STEP9_RETRY_PROGRESS_LOG_INTERVAL == 0:
                    self.logger.info(
                        f"Step9 row 대기(요소 미노출): grid={grid_id}, row={row_index}, "
                        f"retry={retry}, streak={missing_cb_streak}"
                    )
                if missing_cb_streak >= self.STEP9_MISSING_CB_RETRY_THRESHOLD:
                    self.logger.warning(
                        f"체크박스 요소 미노출 반복으로 row 보류: "
                        f"grid={grid_id}, row={row_index}, streak={missing_cb_streak}"
                    )
                    return "deferred_none"
                time.sleep(0.2)
                continue

            missing_cb_streak = 0

            if self._is_checkbox_checked(cb):
                return "checked"

            # 클릭 전, 이전 row의 지연 팝업이 활성화되어 있으면 먼저 처리
            # (지연 팝업이 활성 상태이면 IROS가 다음 클릭을 무시함)
            pre_outcome = self._handle_large_doc_popup(
                f"pre-click {grid_id} row={row_index}, retry={retry}"
            )
            if pre_outcome not in ("none", "other"):
                self.logger.info(
                    f"pre-click 팝업 처리 완료: grid={grid_id}, row={row_index}, "
                    f"retry={retry}, outcome={pre_outcome}"
                )
                cb = self._get_visible_grid_checkbox_by_row(grid_id, row_index)
                if cb is None:
                    missing_cb_streak += 1
                    time.sleep(0.2)
                    continue
                if self._is_checkbox_checked(cb):
                    return "checked"

            clicked = False
            click_target = cb
            click_target_name = "input"

            try:
                cb_id = cb.get_attribute("id") or ""
                if cb_id:
                    labels = self.driver.find_elements(
                        By.CSS_SELECTOR, f"label[for='{cb_id}']"
                    )
                    for label in labels:
                        if label.is_displayed():
                            click_target = label
                            click_target_name = "label"
                            break
            except Exception:
                pass

            if click_target is cb:
                try:
                    td_target = cb.find_element(By.XPATH, "ancestor::td[1]")
                    if td_target.is_displayed():
                        click_target = td_target
                        click_target_name = "td"
                except Exception:
                    pass

            if retry == 0:
                self.logger.info(
                    f"Step9 click target: grid={grid_id}, row={row_index}, "
                    f"target={click_target_name}"
                )

            try:
                ActionChains(self.driver).move_to_element(click_target).pause(0.05).click(
                    click_target
                ).perform()
                clicked = True
            except Exception:
                clicked = self.smart_click(
                    click_target,
                    f"Step9 체크박스 ({grid_id} row={row_index}, retry={retry}, target={click_target_name})",
                )
                if not clicked and click_target is not cb:
                    clicked = self.smart_click(
                        cb,
                        f"Step9 체크박스 ({grid_id} row={row_index}, retry={retry}, target=input_fallback)",
                    )

            if not clicked:
                click_fail_streak += 1
                if retry == 0 or retry % self.STEP9_RETRY_PROGRESS_LOG_INTERVAL == 0:
                    self.logger.info(
                        f"Step9 row 대기(클릭 실패): grid={grid_id}, row={row_index}, "
                        f"retry={retry}, streak={click_fail_streak}"
                    )
                if click_fail_streak >= self.STEP9_MISSING_CB_RETRY_THRESHOLD:
                    self.logger.warning(
                        f"클릭 실패 반복으로 row 보류: "
                        f"grid={grid_id}, row={row_index}, streak={click_fail_streak}"
                    )
                    return "deferred_none"
                time.sleep(0.2)
                continue

            click_fail_streak = 0

            time.sleep(self.SLEEP_CLICK)
            outcome = self._wait_checkbox_or_popup(grid_id, row_index)

            if outcome == "checked":
                return "checked"

            if outcome in ("20", "100", "missing_selection", "other"):
                none_streak = 0

                cb_id = ""
                cb_row_idx = ""
                try:
                    cb_id = cb.get_attribute("id") or ""
                    cb_row_idx = cb.get_attribute("data-rowindex") or ""
                except Exception:
                    pass

                if outcome == "100":
                    hundred_streak += 1
                    self.logger.info(
                        f"100매 반복 상태: grid={grid_id}, row={row_index}, "
                        f"retry={retry}, streak={hundred_streak}, "
                        f"cb_id={cb_id}, row_idx={cb_row_idx}"
                    )
                else:
                    hundred_streak = 0

                capture = False
                if outcome == "100" and (
                    retry == 0 or retry % self.STEP9_POPUP_CAPTURE_INTERVAL == 0
                ):
                    capture = True
                elif outcome in ("20", "missing_selection"):
                    capture = True

                self._handle_large_doc_popup(
                    f"{grid_id} row={row_index}, retry={retry}",
                    capture=capture,
                )

                # 20매 팝업 수락 = 체크 성공으로 처리
                # WebSquare는 수락 후 DOM checked 속성이 즉시 갱신되지 않으므로
                # _is_checkbox_checked 재확인 없이 바로 성공으로 반환
                if outcome == "20":
                    self.logger.info(
                        f"20매 팝업 수락 완료 → checked: grid={grid_id}, row={row_index}"
                    )
                    return "checked"

                cb_after = self._get_visible_grid_checkbox_by_row(grid_id, row_index)
                if self._is_checkbox_checked(cb_after):
                    return "checked"

                if outcome == "100" and hundred_streak >= defer_limit:
                    self.logger.warning(
                        f"100매 팝업 연속 {defer_limit}회로 row 보류: "
                        f"grid={grid_id}, row={row_index}"
                    )
                    return "deferred_100"

            elif outcome == "none":
                hundred_streak = 0
                none_streak += 1
                if retry == 0 or retry % self.STEP9_RETRY_PROGRESS_LOG_INTERVAL == 0:
                    self.logger.info(
                        f"Step9 row 대기(무응답): grid={grid_id}, row={row_index}, "
                        f"retry={retry}, streak={none_streak}"
                    )

                if none_streak >= self.STEP9_DEFER_NONE_RETRY_THRESHOLD:
                    self.logger.warning(
                        f"무응답 반복으로 row 보류: "
                        f"grid={grid_id}, row={row_index}, streak={none_streak}"
                    )
                    self._save_step9_popup_snapshot(
                        "row_no_response",
                        f"{grid_id}_row{row_index}_retry{retry}",
                    )
                    return "deferred_none"
            else:
                hundred_streak = 0
                none_streak = 0

            time.sleep(0.2)

        self.logger.warning(
            f"체크박스 재시도 초과 ({grid_id} row={row_index}, max={retry_limit})"
        )
        self._save_step9_popup_snapshot(
            "checkbox_retry_exhausted",
            f"{grid_id}_row{row_index}_max{retry_limit}",
        )
        return "failed"

    def _grid_can_scroll(self, scroll_id: str) -> bool:
        """
        가상 스크롤 div가 추가 스크롤 가능한 상태인지 확인합니다.
        """
        try:
            return bool(
                self.driver.execute_script(
                    "var el = document.getElementById(arguments[0]);"
                    "if (!el) return false;"
                    "return el.scrollTop + el.clientHeight < el.scrollHeight - 1;",
                    scroll_id,
                )
            )
        except Exception:
            return False

    def _scroll_grid_down(self, scroll_id: str, delta: int | None = None) -> bool:
        """
        가상 스크롤 div를 아래로 이동하고 실제 이동 여부를 반환합니다.
        """
        move_delta = delta or self.STEP9_GRID_SCROLL_DELTA

        try:
            result = self.driver.execute_script(
                "var el = document.getElementById(arguments[0]);"
                "if (!el) return {exists:false, moved:false};"
                "var before = el.scrollTop;"
                "el.scrollTop = Math.min(el.scrollTop + arguments[1], el.scrollHeight);"
                "el.dispatchEvent(new Event('scroll'));"
                "return {exists:true, moved:(el.scrollTop > before)};",
                scroll_id,
                move_delta,
            )
            return bool(result and result.get("exists") and result.get("moved"))
        except Exception:
            return False

    def _set_grid_scroll_top(self, scroll_id: str, top: int = 0) -> bool:
        """
        가상 스크롤 div의 scrollTop을 지정값으로 이동합니다.
        """
        try:
            return bool(
                self.driver.execute_script(
                    "var el = document.getElementById(arguments[0]);"
                    "if (!el) return false;"
                    "el.scrollTop = arguments[1];"
                    "el.dispatchEvent(new Event('scroll'));"
                    "return true;",
                    scroll_id,
                    top,
                )
            )
        except Exception:
            return False

    def _reset_grid_to_top(self, grid_id: str, scroll_id: str) -> None:
        """
        Step9 처리 시작 전 그리드를 최상단으로 보정합니다.
        """
        for _ in range(self.STEP9_SCROLL_TOP_SETTLE_RETRIES):
            self._set_grid_scroll_top(scroll_id, 0)
            time.sleep(self.SLEEP_INPUT)

            visible_rows = self._get_visible_grid_rows(grid_id)
            if visible_rows and min(visible_rows) == 0:
                break

        visible_rows = self._get_visible_grid_rows(grid_id)
        if visible_rows:
            self.logger.info(
                f"Step9 grid 시작 row 범위: grid={grid_id}, rows={visible_rows}"
            )

    def _focus_grid_row(self, grid_id: str, scroll_id: str, row_index: int) -> bool:
        """
        지정 rowindex가 현재 뷰포트에 나타나도록 스크롤합니다.
        """
        if self._get_visible_grid_checkbox_by_row(grid_id, row_index) is not None:
            return True

        self._set_grid_scroll_top(scroll_id, 0)
        time.sleep(self.SLEEP_INPUT)

        for _ in range(self.STEP9_MAX_ROW_FOCUS_SCROLLS):
            if self._get_visible_grid_checkbox_by_row(grid_id, row_index) is not None:
                return True

            if not self._grid_can_scroll(scroll_id):
                break
            if not self._scroll_grid_down(scroll_id):
                break
            time.sleep(self.SLEEP_INPUT)

        return self._get_visible_grid_checkbox_by_row(grid_id, row_index) is not None

    def _process_grid_checkboxes(self, grid_id: str, max_passes: int = 1) -> None:
        """
        가상 스크롤 그리드의 개별 항목 체크박스를 처리합니다.

        처리 원칙:
            - 시작 시 스크롤을 최상단으로 보정
            - visible slot 인덱스가 아닌 data-rowindex 기준으로 추적
            - 100매 팝업이 연속 임계치에 도달한 row는 보류 후 재방문
        """
        scroll_id = f"{grid_id}_scrollY_div"

        for pass_num in range(1, max_passes + 1):
            attempted_rows: set[int] = set()
            checked_rows: set[int] = set()
            failed_rows: set[int] = set()
            deferred_rows: set[int] = set()

            self._reset_grid_to_top(grid_id, scroll_id)

            while True:
                visible_rows = self._get_visible_grid_rows(grid_id)

                for row_index in visible_rows:
                    if row_index in checked_rows or row_index in failed_rows:
                        continue
                    if row_index in deferred_rows:
                        continue

                    cb = self._get_visible_grid_checkbox_by_row(grid_id, row_index)
                    if self._is_checkbox_checked(cb):
                        checked_rows.add(row_index)
                        continue

                    attempted_rows.add(row_index)
                    outcome = self._click_grid_row_until_checked(
                        grid_id,
                        row_index,
                        max_retries=self.STEP9_MAX_ROW_RETRIES,
                        defer_after_100=self.STEP9_DEFER_100_RETRY_THRESHOLD,
                    )

                    if outcome == "checked":
                        checked_rows.add(row_index)
                    elif outcome in ("deferred_100", "deferred_none"):
                        deferred_rows.add(row_index)
                    else:
                        failed_rows.add(row_index)

                if not self._grid_can_scroll(scroll_id):
                    break
                if not self._scroll_grid_down(scroll_id):
                    break
                time.sleep(self.SLEEP_INPUT)

            for revisit_round in range(1, self.STEP9_DEFER_REVISIT_ROUNDS + 1):
                if not deferred_rows:
                    break

                self.logger.info(
                    f"Step9 보류 row 재시도: grid={grid_id}, round={revisit_round}, "
                    f"rows={sorted(deferred_rows)}"
                )

                progressed = False
                next_deferred: set[int] = set()

                for row_index in sorted(deferred_rows):
                    if not self._focus_grid_row(grid_id, scroll_id, row_index):
                        self.logger.warning(
                            f"보류 row 가시화 실패: grid={grid_id}, row={row_index}"
                        )
                        next_deferred.add(row_index)
                        continue

                    cb = self._get_visible_grid_checkbox_by_row(grid_id, row_index)
                    if self._is_checkbox_checked(cb):
                        checked_rows.add(row_index)
                        progressed = True
                        continue

                    attempted_rows.add(row_index)
                    outcome = self._click_grid_row_until_checked(
                        grid_id,
                        row_index,
                        max_retries=self.STEP9_MAX_ROW_RETRIES,
                        defer_after_100=self.STEP9_DEFER_100_RETRY_THRESHOLD,
                    )

                    if outcome == "checked":
                        checked_rows.add(row_index)
                        progressed = True
                    elif outcome in ("deferred_100", "deferred_none"):
                        next_deferred.add(row_index)
                    else:
                        failed_rows.add(row_index)

                deferred_rows = next_deferred

                if not progressed and deferred_rows:
                    self.logger.info(
                        f"보류 row 재시도 무진전: grid={grid_id}, round={revisit_round}"
                    )

                time.sleep(self.SLEEP_INPUT)

            unresolved_rows = sorted(set(failed_rows) | set(deferred_rows))
            self.logger.info(
                f"Step9 grid 처리 완료: grid={grid_id}, pass={pass_num}, "
                f"attempted={len(attempted_rows)}, checked={len(checked_rows)}, "
                f"deferred_left={len(deferred_rows)}, failed={len(unresolved_rows)}"
            )

            if unresolved_rows:
                self.logger.warning(
                    f"Step9 미해결 row: grid={grid_id}, rows={unresolved_rows}"
                )

            if not unresolved_rows:
                break

    def preprocess_address(self, address: str) -> str:
        """
        IROS 검색용 주소를 전처리합니다.

        Input:
            address (str): 원본 주소 문자열

        Output:
            str: 괄호 내용이 제거된 주소 문자열

        Exception:
            없음

        Description:
            - 괄호 안의 법정동명, 건물명 등을 제거합니다.
            - 예: "서울특별시 중구 동호로33길 15 (오장동)" → "서울특별시 중구 동호로33길 15"
            - 주소 API 도입 시 전처리 로직 삭제 가능성 있음
        """
        cleaned = re.sub(r"\s*\([^)]*\)", "", address)
        self.logger.info(f"주소 전처리 - 원본: {address}")
        self.logger.info(f"주소 전처리 - 결과: {cleaned}")
        return cleaned.strip()

    def run_step(
        self,
        step_num: int,
        step_name: str,
        action_fn: Callable[[], None],
        verify_fn: Callable[[], bool] | None = None,
        verify_msg: str = "",
    ) -> bool:
        """
        자동화 단계를 실행하고 결과를 검증합니다.

        Input:
            step_num (int): 단계 번호
            step_name (str): 단계 이름 (스크린샷 파일명에 사용)
            action_fn (Callable[[], None]): 실행할 동작 함수
            verify_fn (Callable[[], bool] | None): 검증 함수 (None이면 검증 생략)
            verify_msg (str): 검증 성공/실패 시 출력할 메시지

        Output:
            bool: 단계 실행 및 검증 성공 여부

        Exception:
            없음 (내부에서 모두 처리)

        Description:
            - action_fn 실행 후 예외 발생 시 실패 스크린샷을 저장하고 False를 반환합니다.
            - verify_fn이 있으면 추가 검증을 수행합니다.
            - 성공/실패 여부와 관계없이 스크린샷을 저장합니다.
        """
        self.logger.info(f"=== Step {step_num} 시작: {step_name} ===")
        try:
            action_fn()
        except DuplicatePaymentError:
            self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
            raise
        except UnexpectedAlertPresentException:
            # IROS JS 에러 alert 등 예상치 못한 브라우저 alert 처리
            try:
                alert_text = self.driver.switch_to.alert.text
                self.driver.switch_to.alert.dismiss()
                self.logger.error(
                    f"Step {step_num} 예상치 못한 alert → 닫음: {alert_text}"
                )
            except Exception:
                pass
            self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
            return False
        except Exception as e:
            self.logger.error(
                f"Step {step_num} 예외 발생[{type(e).__name__}]: {step_name} - {str(e)}"
            )
            self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
            return False

        if verify_fn:
            try:
                passed = verify_fn()
            except UnexpectedAlertPresentException:
                try:
                    alert_text = self.driver.switch_to.alert.text
                    self.driver.switch_to.alert.dismiss()
                    self.logger.error(
                        f"Step {step_num} 검증 중 alert → 닫음: {alert_text}"
                    )
                except Exception:
                    pass
                self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
                return False
            except Exception as e:
                self.logger.error(
                    f"Step {step_num} 검증 예외[{type(e).__name__}]: {str(e)}"
                )
                self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
                return False

            if not passed:
                self.logger.error(f"Step {step_num} 검증 실패: {verify_msg}")
                self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
                return False
            self.logger.info(f"Step {step_num} 검증 성공: {verify_msg}")

        self.logger.info(f"Step {step_num} 완료: {step_name}")
        self.save_screenshot(f"step{step_num}_{step_name}")
        return True

    def process_to_payment(
        self, address: str = "서울특별시 영등포구 국회대로53길 24-12, 제4층 제403호"
    ) -> bool:
        """
        주소 입력부터 결제대상 확인 페이지까지 자동화를 수행합니다.

        Input:
            address (str): 부동산 주소 (기본값: 테스트용 주소)

        Output:
            bool: 결제대상 확인 페이지 도달 성공 여부

        Exception:
            없음 (내부에서 모두 처리)

        Description:
            - step 1~9: 메인 접속 → 열람·발급 이동 → 주소 검색 → 부동산 선택
              → 소재지번 선택 → 발급 옵션 → 공동담보/매매 체크 → 결제대상 확인
            - 각 단계 실패 시 즉시 False를 반환합니다.
        """
        self.logger.info(f"===== process_to_payment 시작 - 주소: {address} =====")

        # 1단계: 메인 페이지 접속
        def step1():
            self.driver.get("https://www.iros.go.kr/index.jsp")
            time.sleep(self.SLEEP_PAGE_LOAD)

        if not self.run_step(
            1,
            "main_page",
            step1,
            lambda: "iros" in self.driver.current_url,
            "URL에 iros 포함 확인",
        ):
            return False

        # 2단계: 열람·발급 메뉴 이동
        def step2():
            # 메인페이지 초기 로딩 처리 중(___processbar2) 오버레이 해소 대기
            self.wait_for_loading()
            self.click_by_text("열람", "span", "열람 드롭다운")
            time.sleep(self.SLEEP_CLICK)
            self.click_by_text("열람·발급", "a", "부동산 열람·발급 메뉴")
            self.wait_for_loading()
            time.sleep(self.SLEEP_SCROLL)

        if not self.run_step(
            2,
            "issue_page",
            step2,
            lambda: self.element_exists(By.XPATH, self.XPATH_ADDRESS_INPUT),
            "주소 입력란 존재 확인",
        ):
            return False

        # 3단계: 주소 입력 및 검색
        def step3():
            # 주소 전처리 (괄호 안 내용 제거)
            cleaned_address = self.preprocess_address(address)
            addr_input = self.wait.until(
                EC.presence_of_element_located((By.XPATH, self.XPATH_ADDRESS_INPUT))
            )
            addr_input.click()
            addr_input.send_keys(cleaned_address + Keys.RETURN)
            # WebSquare 그리드 렌더링 대기 (실험: readyState + 그리드 행 체크)
            if not self.wait_for_grid_ready(self.SRCH_GRID, timeout=30):
                self.logger.warning("그리드 렌더링 대기 실패 - 폴백으로 sleep(2) 추가")
                time.sleep(2)

        def verify3():
            cb = self.driver.find_elements(By.ID, self.SRCH_CB_ID)
            if cb:
                self.logger.info("검색 결과: 체크박스 확인됨")
                return True
            return False

        if not self.run_step(
            3, "search_result", step3, verify3, "검색 결과 테이블 존재 확인"
        ):
            return False

        # 4단계: 첫 번째 부동산 선택 (검색 결과 그리드 ID 기반)
        def step4():
            cb = self.driver.find_elements(By.ID, self.SRCH_CB_ID)
            if cb:
                self.smart_click(cb[0], "첫 번째 부동산 체크박스")
                time.sleep(self.SLEEP_CLICK)

        if not self.run_step(
            4,
            "property_selected",
            step4,
            lambda: self.verify_checkbox_selected(self.SRCH_CB_ID),
            "체크박스 선택 상태 확인",
        ):
            return False

        # 5단계: 다음 → 소재지번 선택 페이지
        def step5():
            self.click_next_button()
            self.wait_for_loading()
            time.sleep(self.SLEEP_PAGE_LOAD)

        if not self.run_step(
            5,
            "location_page",
            step5,
            lambda: self.element_exists(By.XPATH, "//*[contains(text(), '소재지번')]"),
            "소재지번 선택 페이지 확인",
        ):
            return False

        # 6단계: 소재지번 행 클릭으로 선택 (grd_loc_srch_rslt 그리드 지정)
        def step6():
            # WebSquare grd_loc_srch_rslt에서 1번째 셀(체크박스)은 직접 클릭 시
            # 내부 data model이 갱신되지 않아 2번째 셀(데이터 셀)을 클릭해야 선택됨.
            loc_row = self.wait.until(
                EC.presence_of_element_located(
                    (
                        By.CSS_SELECTOR,
                        f"#{self.LOC_GRID} tbody tr.grid_body_row td:nth-child(2)",
                    )
                )
            )
            self.smart_click(loc_row, "소재지번 첫 번째 행")
            time.sleep(self.SLEEP_CLICK)

        if not self.run_step(
            6,
            "location_selected",
            step6,
            lambda: self.verify_checkbox_selected(self.LOC_CB_ID),
            "소재지번 체크박스 선택 상태 확인",
        ):
            return False

        # 7단계: 다음 → 발급 옵션 페이지
        def step7():
            self.click_next_button()
            self.wait_for_loading()
            time.sleep(self.SLEEP_PAGE_TRANSITION)

        def verify7():
            # 정확한 팝업 문구로 체크 (안내문구 오탐 방지)
            if self.element_exists(
                By.XPATH,
                "//*[contains(text(), '열람발급할 부동산을 선택하시기 바랍니다')]",
            ):
                self.logger.error("부동산 미선택 팝업 감지!")
                return False
            # 발급 옵션 페이지 진입 확인
            if self.element_exists(By.XPATH, "//*[contains(text(), '용도')]"):
                return True
            self.logger.error("발급 옵션 페이지가 아님")
            return False

        if not self.run_step(
            7, "issue_options", step7, verify7, "발급 옵션 페이지 진입 확인"
        ):
            return False

        # 8단계: 용도 페이지에서 공동담보/전세목록, 매매목록 체크 + 다음
        def step8():
            # 집합건물(아파트 등)에서는 발급 옵션 페이지 진입 후 하단 버튼 영역이
            # 숨겨진 채로 나타남. 부동산 그리드 행을 클릭해야 섹션이 활성화됨.
            # (비집합건물은 버튼 영역이 처음부터 visible → 즉시 통과)
            try:
                WebDriverWait(self.driver, 3).until(
                    EC.visibility_of_element_located((By.ID, self.BTN_AREA_ID))
                )
                self.logger.info("하단 버튼 영역 활성화 상태 확인")
            except TimeoutException:
                self.logger.info("하단 버튼 영역 비활성 → 부동산 그리드 행 클릭 시도")
                try:
                    row = self.driver.find_element(
                        By.CSS_SELECTOR,
                        f"#{self.PROP_GRID_ID} .grid_body_row",
                    )
                    self.driver.execute_script("arguments[0].click();", row)
                    self.logger.info("부동산 그리드 행 클릭 완료")
                    time.sleep(self.SLEEP_PAGE_TRANSITION)
                except Exception as e:
                    self.logger.warning(f"부동산 그리드 행 클릭 실패: {e}")

            for cb_id, name in [
                (self.CHECKBOX_JDGB, "공동담보/전세목록"),
                (self.CHECKBOX_TRADE, "매매목록"),
            ]:
                cb = self.driver.find_element(By.ID, cb_id)
                if not cb.is_selected():
                    self.smart_click(cb, name)
                    time.sleep(self.SLEEP_INPUT)
            self.driver.execute_script(
                "window.scrollTo(0, document.body.scrollHeight);"
            )
            time.sleep(self.SLEEP_CLICK)
            self.click_next_button()
            self.wait_for_loading()
            time.sleep(self.SLEEP_PAGE_TRANSITION)

        def verify8():
            try:
                self.wait.until(
                    EC.presence_of_element_located(
                        (By.XPATH, "//*[contains(text(), '공개여부')]")
                    )
                )
                return True
            except TimeoutException:
                self.logger.error("주민번호 공개여부 페이지가 아님")
                return False

        if not self.run_step(
            8,
            "detail_options_page",
            step8,
            verify8,
            "공동담보/매매/주민번호 공개여부 페이지 진입 확인",
        ):
            return False

        # 9단계: 개별 항목 체크 → 다음
        def step9():
            # (주민)등록번호 공개여부는 기본값이 '미공개'이므로 별도 라디오 클릭 불필요.
            # 공동담보/전세/매매 개별 항목 체크박스를 가상 스크롤 전체 범위에서 모두 체크한다.
            # 100매 팝업은 '확인' 후 동일 항목 재시도, 20매 팝업은 '예' 후 진행한다.
            grid_ids = [
                "mf_wfm_potal_main_wfm_content_grd_cmort_list",
                "mf_wfm_potal_main_wfm_content_grd_trade_list",
            ]

            for grid_id in grid_ids:
                self._process_grid_checkboxes(grid_id, max_passes=1)

            self.logger.info("추가사항 개별 항목 체크 완료")
            self.save_screenshot("step9_checkboxes_after_loop")

            self.driver.execute_script(
                "window.scrollTo(0, document.body.scrollHeight);"
            )
            time.sleep(self.SLEEP_SCROLL)
            self.click_next_button()

            # 다음 클릭 직후에도 관련 팝업이 지연 발생할 수 있으므로 재확인
            self.wait_for_loading()
            time.sleep(self.SLEEP_GRID_RENDER)
            for retry in range(5):
                popup_type = self._handle_large_doc_popup(
                    f"step9_next retry={retry}"
                )

                if popup_type == "missing_selection":
                    self.logger.warning("누락 팝업으로 인해 항목 재체크를 수행합니다.")
                    for grid_id in grid_ids:
                        self._process_grid_checkboxes(grid_id, max_passes=1)

                    self.driver.execute_script(
                        "window.scrollTo(0, document.body.scrollHeight);"
                    )
                    time.sleep(self.SLEEP_SCROLL)
                    self.click_next_button()
                    self.wait_for_loading()
                    time.sleep(self.SLEEP_GRID_RENDER)
                    continue

                if popup_type in ("none", "other"):
                    break

                time.sleep(0.2)

            self.wait_for_loading()
            time.sleep(self.SLEEP_PAGE_TRANSITION)

        def verify9():
            # 결제대상 확인 페이지 진입 확인
            # btn_bpay(결제 버튼) 존재 여부로 판단
            # (btn_bpay_list는 이전 페이지에도 존재하므로 구분 필요)
            try:
                self.wait.until(
                    EC.presence_of_element_located(
                        (By.ID, "mf_wfm_potal_main_wfm_content_btn_bpay")
                    )
                )
                return True
            except TimeoutException:
                self.logger.error("결제대상 확인 페이지가 아님 (btn_bpay 없음)")
                return False

        if not self.run_step(
            9, "before_payment", step9, verify9, "결제대상 확인 페이지 진입 확인"
        ):
            return False

        self.logger.info("===== process_to_payment 성공 완료 =====")
        return True


class PaymentHandler:
    """결제 버튼 클릭 후 로그인 → 결제 완료까지 처리"""

    # IROS 요소 ID 상수
    TAB_PP_ID = "mf_wfm_potal_main_wfm_content_tac_bpay_mthd_tab_tab_pp_tabHTML"
    AGREE_ALL_ID = "mf_wfm_potal_main_wfm_content_chk_whl_agree_input_0"
    AGREE_ITEM_IDS = [
        "mf_wfm_potal_main_wfm_content_chk_base_agree_input_0",
        "mf_wfm_potal_main_wfm_content_chk_pg_trms1_agree_input_0",
        "mf_wfm_potal_main_wfm_content_chk_pg_trms2_agree_input_0",
        "mf_wfm_potal_main_wfm_content_chk_pg_trms3_agree_input_0",
        "mf_wfm_potal_main_wfm_content_chk_pg_trms4_agree_input_0",
    ]
    ISSUE_GRID_ID = "mf_wfm_potal_main_wfm_content_grd_nview_nissue_list"
    ISSUE_CHECKBOX_ID = f"G_{ISSUE_GRID_ID}___checkbox_chk_sel_0"

    def __init__(self, bot: SimpleIrosBot) -> None:
        """
        결제 핸들러를 초기화합니다.

        Input:
            bot (SimpleIrosBot): 드라이버/웨이트/로거를 공유할 봇 인스턴스

        Output:
            None

        Exception:
            없음

        Description:
            - SimpleIrosBot의 driver, wait, logger를 공유받아 사용합니다.
        """
        self.bot = bot
        self.driver = bot.driver
        self.wait = bot.wait
        self.logger = bot.logger
        self.logger.info("PaymentHandler 초기화 완료")

    def find_visible(self, xpath: str) -> WebElement | None:
        """
        XPath에 매칭되는 요소 중 화면에 표시된 첫 번째 요소를 반환합니다.

        Input:
            xpath (str): 검색할 XPath 표현식

        Output:
            WebElement | None: 표시된 첫 번째 요소, 없으면 None

        Exception:
            없음

        Description:
            - SimpleIrosBot.find_visible에 위임합니다.
        """
        return self.bot.find_visible(xpath)

    def is_login_modal_open(self) -> bool:
        """
        비회원 로그인 모달이 화면에 표시되어 있는지 확인합니다.

        Input:
            없음

        Output:
            bool: 로그인 모달 표시 여부

        Exception:
            없음

        Description:
            - 로그인 ID 입력 필드(popup_user_id)의 visible 여부로 판단합니다.
        """
        modal = self.find_visible(
            "//input[contains(@id, 'popup_user_id') and contains(@id, '___input')]"
        )
        if modal:
            self.logger.info(
                f"로그인 모달 감지: True (ID: {modal.get_attribute('id')})"
            )
            return True
        self.logger.info("로그인 모달 없음")
        return False

    def login(self, phone: str | None = None, password: str | None = None) -> bool:
        """
        비회원 로그인을 수행합니다.

        Input:
            phone (str | None): 전화번호 (None이면 환경변수 IROS_PHONE_NUMBER 사용)
            password (str | None): 비밀번호 (None이면 환경변수 IROS_TEMPORARY_PASSWORD 사용)

        Output:
            bool: 로그인 성공 여부

        Exception:
            없음 (내부에서 모두 처리)

        Description:
            - 전화번호/비밀번호 입력 → 로그인 버튼 클릭 → 팝업 처리 순으로 진행합니다.
            - 로그인 모달이 사라지면 성공으로 판단합니다.
        """
        self.logger.info("로그인 프로세스 시작")
        phone = phone or os.environ.get("IROS_PHONE_NUMBER")
        password = password or os.environ.get("IROS_TEMPORARY_PASSWORD")

        if not phone or not password:
            self.logger.error(
                f"환경변수 미설정 - IROS_PHONE_NUMBER: {'있음' if phone else '없음'}, IROS_TEMPORARY_PASSWORD: {'있음' if password else '없음'}"
            )
            return False
        self.logger.info(f"환경변수 로드 완료 - 전화번호: {phone[:3]}****{phone[-4:]}")

        # 전화번호 입력
        phone_input = self.find_visible(
            "//input[contains(@id, 'popup_nmbr_telnum') and contains(@id, '___input')]"
        )
        if not phone_input:
            self.logger.error("전화번호 필드를 찾을 수 없음")
            self.bot.save_screenshot("FAIL_login_phone_input")
            return False
        self.logger.info(f"전화번호 필드 발견 - ID: {phone_input.get_attribute('id')}")
        phone_input.click()
        time.sleep(self.bot.SLEEP_INPUT)
        phone_input.clear()
        phone_input.send_keys(phone)
        actual_val = phone_input.get_attribute("value")
        self.logger.info(
            f"전화번호 입력 완료 - value: {actual_val[:3]}**** (길이: {len(actual_val)})"
        )

        # 비밀번호 입력 (숫자 4자리)
        pw_input = self.find_visible("//input[contains(@id, 'popup_nmbr_pw')]")
        if not pw_input:
            pw_fields = self.driver.find_elements(
                By.XPATH, "//input[contains(@id, 'popup_nmbr_pw')]"
            )
            pw_input = pw_fields[0] if pw_fields else None
        if not pw_input:
            self.logger.error("비밀번호 필드를 찾을 수 없음")
            self.bot.save_screenshot("FAIL_login_pw_input")
            return False
        self.logger.info(
            f"비밀번호 필드 발견 - ID: {pw_input.get_attribute('id')}, type: {pw_input.get_attribute('type')}"
        )
        pw_input.click()
        time.sleep(self.bot.SLEEP_INPUT)
        pw_input.clear()
        pw_input.send_keys(password)
        actual_pw = pw_input.get_attribute("value")
        self.logger.info(f"비밀번호 입력 완료 - value 길이: {len(actual_pw)}")

        self.bot.save_screenshot("login_after_input")

        # 비회원 로그인 버튼 클릭 (btn_popup_nmbr_login)
        login_btn = self.find_visible("//input[contains(@id, 'btn_popup_nmbr_login')]")
        if not login_btn:
            self.logger.error("비회원 로그인 버튼을 찾을 수 없음")
            self.bot.save_screenshot("FAIL_login_btn")
            return False
        self.logger.info(f"로그인 버튼 클릭 - ID: {login_btn.get_attribute('id')}")
        self.bot.smart_click(login_btn, "비회원 로그인 버튼")
        time.sleep(self.bot.SLEEP_PAGE_LOAD)

        # 브라우저 alert 체크 (TOUCHENEX 등 보안 프로그램 alert)
        try:
            alert = self.driver.switch_to.alert
            alert_text = alert.text
            self.logger.warning(f"{alert_text}")
            alert.accept()
            time.sleep(self.bot.SLEEP_SCROLL)
        except Exception:
            pass

        self.bot.save_screenshot("login_after_submit")

        # WebSquare DOM 팝업 처리 — 정보 확인 or 에러 팝업
        # "숙지하시기 바랍니다": 비회원 로그인 정보 확인 팝업의 본문 문구 (2026-03 기준 IROS UI)
        confirm_popup = self.find_visible("//*[contains(., '숙지하시기 바랍니다')]")
        # "일치하지 않습니다": 전화번호/비밀번호 불일치 에러 팝업 문구
        error_popup = self.find_visible("//*[contains(., '일치하지 않습니다')]")

        if confirm_popup:
            self.logger.info("비회원 로그인 정보 확인 팝업 감지")
            # btn_confirm2 = 확인 버튼 (btn_confirm1 = 취소일 수 있음)
            confirm_btn = self.find_visible(
                "//a[contains(@id, 'btn_confirm2')]"
            ) or self.find_visible("//a[contains(@id, 'btn_confirm')]")
            if confirm_btn:
                self.logger.info(f"확인 버튼 ID: {confirm_btn.get_attribute('id')}")
                self.bot.smart_click(confirm_btn, "확인 버튼")
                time.sleep(self.bot.SLEEP_PAGE_LOAD)
            else:
                self.logger.warning("확인 버튼을 찾을 수 없음")
            self.bot.save_screenshot("login_confirmed")
        elif error_popup:
            self.logger.error(f"로그인 실패 팝업: {error_popup.text}")
            confirm_btn = self.find_visible("//a[contains(@id, 'btn_confirm')]")
            if confirm_btn:
                self.bot.smart_click(confirm_btn, "에러 팝업 확인 버튼")
            self.bot.save_screenshot("FAIL_login_error")
            return False

        # 로그인 모달이 사라졌으면 성공
        if not self.is_login_modal_open():
            self.logger.info("비회원 로그인 성공!")
            return True

        self.logger.error("로그인 실패 - 모달이 여전히 열려있음")
        self.bot.save_screenshot("FAIL_login_modal_still_open")
        return False

    def process_payment(self) -> bool:
        """
        결제 버튼 클릭부터 결제 완료까지 수행합니다.

        Input:
            없음

        Output:
            bool: 결제 완료 성공 여부

        Exception:
            DuplicatePaymentError: step12에서 '중복결제 확인' 팝업이 감지된 경우 발생.
                호출 측에서 S3의 기존 PDF URL을 반환하도록 처리해야 합니다.

        Description:
            - step 10~17: 결제 클릭 → 로그인 → 선불전자지급수단 입력
              → 약관 동의 → 결제 실행 → 완료 팝업 확인
            - 각 단계 실패 시 즉시 False를 반환합니다.
        """
        self.logger.info("===== process_payment 시작 =====")

        # 10단계: 결제 버튼 클릭
        def step10():
            self.bot.click_by_id("mf_wfm_potal_main_wfm_content_btn_bpay", "결제 버튼")
            time.sleep(self.bot.SLEEP_PAGE_LOAD)
            try:
                alert = self.driver.switch_to.alert
                self.logger.warning(f"{alert.text}")
                alert.accept()
                time.sleep(self.bot.SLEEP_PAGE_LOAD)
            except Exception:
                pass
            time.sleep(self.bot.SLEEP_SCROLL)

        if not self.bot.run_step(10, "payment_click", step10):
            return False

        # 11단계: 로그인
        def step11():
            time.sleep(self.bot.SLEEP_CLICK)  # 로그인 모달 등장 대기
            if self.is_login_modal_open():
                self.logger.info("로그인 모달 감지 → 비회원 로그인 시도")
                if not self.login():
                    raise Exception("로그인 실패")
            else:
                self.logger.info("이미 로그인 상태 → 로그인 스킵")

        if not self.bot.run_step(11, "login", step11):
            return False

        # 12단계: 결제 페이지 진입 확인
        def step12():
            self.bot.wait_for_loading()
            # 중복결제 확인 팝업 감지: 같은 주소 등기부등본이 이미 발급·S3 저장됨
            if self.bot.element_exists(By.XPATH, "//*[contains(., '중복결제 확인')]"):
                self.logger.warning("중복결제 확인 팝업 감지 → DuplicatePaymentError")
                raise DuplicatePaymentError()

        def verify12():
            return self.bot.element_exists(
                By.XPATH, "//*[contains(text(), '결제 요약정보')]"
            )

        if not self.bot.run_step(
            12, "payment_page", step12, verify12, "결제 페이지 진입 확인"
        ):
            return False

        # 13단계: 선불전자지급수단 탭 클릭
        def step13():
            self.bot.click_by_id(self.TAB_PP_ID, "선불전자지급수단 탭")
            time.sleep(self.bot.SLEEP_PAGE_LOAD)

        if not self.bot.run_step(13, "prepaid_tab", step13):
            return False

        # 14단계: 코드 및 비밀번호 입력
        if not self.enter_prepaid_info():
            return False

        # 15단계: 약관 전체 동의
        def step15():
            self.driver.execute_script(
                "window.scrollTo(0, document.body.scrollHeight);"
            )
            time.sleep(self.bot.SLEEP_CLICK)
            # 전체 동의 먼저 클릭
            whl = self.driver.find_elements(By.ID, self.AGREE_ALL_ID)
            if whl and not whl[0].is_selected():
                self.bot.smart_click(whl[0], "전체 동의 체크박스")
                time.sleep(self.bot.SLEEP_CLICK)
            # IROS WebSquare에서 전체 동의 클릭이 개별 항목의 checked 상태를
            # 자동으로 갱신하지 않는 경우가 있어 개별 항목도 명시적으로 확인·클릭함.
            for agree_id in self.AGREE_ITEM_IDS:
                cb = self.driver.find_elements(By.ID, agree_id)
                if cb and not cb[0].is_selected():
                    self.bot.smart_click(
                        cb[0], f"약관 동의 ({agree_id.split('_')[-2]})"
                    )
                    time.sleep(self.bot.SLEEP_INPUT)

        def verify15():
            for agree_id in self.AGREE_ITEM_IDS:
                cb = self.driver.find_elements(By.ID, agree_id)
                if not cb or not cb[0].is_selected():
                    self.logger.error(f"미체크: {agree_id}")
                    return False
            return True

        if not self.bot.run_step(
            15, "agree_all", step15, verify15, "약관 전체 동의 확인"
        ):
            return False

        # 16단계: 결제하기 버튼 클릭
        def step16():
            # step10의 btn_bpay(결제대상 확인 페이지 결제 버튼)와 동일 ID이나,
            # 현재 페이지는 선불전자지급수단 입력 완료 후의 최종 결제 실행 버튼임.
            pay_btn = self.driver.find_element(
                By.ID, "mf_wfm_potal_main_wfm_content_btn_bpay"
            )
            self.bot.smart_click(pay_btn, "결제하기 버튼")
            time.sleep(self.bot.SLEEP_POPUP)
            # 알림/확인 팝업 처리
            try:
                alert = self.driver.switch_to.alert
                self.logger.warning(f"{alert.text}")
                alert.accept()
                time.sleep(self.bot.SLEEP_PAGE_LOAD)
            except Exception:
                pass
            # WebSquare 확인 팝업 처리 ("수수료 결제를 요청하시겠습니까?")
            confirm = self.find_visible(
                "//*[contains(., '요청하시겠습니까') or contains(., '결제하시겠습니까') or contains(., '결제를 진행')]"
            )
            if confirm:
                self.logger.info("결제 확인 팝업 감지")
                confirm_btn = self.find_visible("//a[contains(@id, 'btn_confirm2')]")
                if confirm_btn:
                    self.bot.smart_click(confirm_btn, "결제 확인 버튼")
                    time.sleep(self.bot.SLEEP_POPUP)

        if not self.bot.run_step(16, "pay_submit", step16):
            return False

        # 17단계: 결제 완료 팝업 확인 버튼 클릭
        def step17():
            time.sleep(self.bot.SLEEP_POPUP)
            self.logger.info("결제 완료 팝업 확인 버튼 탐색 시작")

            # 팝업 확인 버튼은 <input type="button" value="확인"> 형태
            # ID 패턴: *_wframe_btn_cfrm
            confirm_btn = self.find_visible(
                "//input[@type='button' and contains(@id, '_wframe_btn_cfrm') and @value='확인']"
            )

            if confirm_btn:
                btn_id = confirm_btn.get_attribute("id")
                self.logger.info(f"결제 완료 확인 버튼 발견 - ID: {btn_id}")
                self.bot.smart_click(confirm_btn, "결제 완료 팝업 확인 버튼")
                time.sleep(self.bot.SLEEP_PAGE_LOAD)
            else:
                self.logger.error("결제 완료 팝업 확인 버튼을 찾지 못했습니다")
                raise RuntimeError("결제 완료 팝업 확인 버튼 미발견")

        if not self.bot.run_step(17, "close_payment_popup", step17):
            return False

        self.logger.info("===== process_payment 성공 완료 =====")
        return True

    def process_issue(self) -> bool:
        """
        결제 완료 후 열람/발급 및 PDF 다운로드를 수행합니다.

        Input:
            없음

        Output:
            bool: 열람/발급 완료 성공 여부

        Exception:
            없음 (내부에서 모두 처리)

        Description:
            - step 18~20: 미열람 항목 선택 → 열람 버튼 클릭 → PDF 저장
            - 각 단계 실패 시 즉시 False를 반환합니다.
        """
        self.logger.info("===== process_issue 시작 =====")

        # 18단계: 미열람 항목 선택
        def step18():
            time.sleep(self.bot.SLEEP_PAGE_LOAD)
            # 첫 번째 미열람 항목 체크박스 클릭
            checkbox = self.driver.find_element(By.ID, self.ISSUE_CHECKBOX_ID)
            self.bot.smart_click(checkbox, "첫 번째 미열람 항목 체크박스")
            time.sleep(self.bot.SLEEP_CLICK)

        if not self.bot.run_step(
            18,
            "select_unviewed_item",
            step18,
            lambda: self.bot.verify_checkbox_selected(self.ISSUE_CHECKBOX_ID),
            "미열람 항목 선택 확인",
        ):
            return False

        # 19단계: 열람 버튼 클릭
        def step19():
            self.bot.click_by_id("btn_issue", "열람 버튼")
            time.sleep(self.bot.SLEEP_POPUP)
            # alert 처리
            try:
                alert = self.driver.switch_to.alert
                self.logger.warning(f"{alert.text}")
                alert.accept()
                time.sleep(self.bot.SLEEP_PAGE_LOAD)
            except Exception:
                pass

        if not self.bot.run_step(19, "click_issue_button", step19):
            return False

        # 20단계: 열람 팝업에서 저장 버튼 클릭
        def step20():
            time.sleep(self.bot.SLEEP_PAGE_LOAD)
            self.logger.info("열람 팝업 저장 버튼 탐색 시작")

            # 저장 버튼은 <input type="button" value="저장"> 형태
            # ID 패턴: *popup*_wframe_btn_download
            save_btn = self.find_visible(
                "//input[@type='button' and contains(@id, '_wframe_btn_download') and @value='저장']"
            )

            if save_btn:
                btn_id = save_btn.get_attribute("id")
                self.logger.info(f"저장 버튼 발견 - ID: {btn_id}")
                self.bot.smart_click(save_btn, "저장 버튼")
                time.sleep(self.bot.SLEEP_PAGE_LOAD)

                # 다운로드 시작 후 추가 대기
                self.logger.info("파일 다운로드 시작")
                time.sleep(self.bot.SLEEP_SCROLL)
            else:
                self.logger.error("PDF 저장 버튼을 찾지 못했습니다")
                raise RuntimeError("PDF 저장 버튼 미발견")

        if not self.bot.run_step(20, "download_pdf", step20):
            return False

        self.logger.info("===== process_issue 성공 완료 =====")
        return True

    def enter_prepaid_info(self) -> bool:
        """
        선불전자지급수단 코드 및 비밀번호를 입력합니다.

        Input:
            없음

        Output:
            bool: 입력 성공 여부

        Exception:
            없음 (내부에서 모두 처리)

        Description:
            - 환경변수 PAYMENT_CODE_1, PAYMENT_CODE_2, PREPAYMENT_PASSWORD를 읽어 입력합니다.
            - 입력 필드를 placeholder/title로 우선 탐색하고, 실패 시 visible input 순서로 폴백합니다.
        """
        self.logger.info("enter_prepaid_info 시작")
        code1 = os.environ.get("PAYMENT_CODE_1")
        code2 = os.environ.get("PAYMENT_CODE_2")
        pw = os.environ.get("PREPAYMENT_PASSWORD")

        if not all([code1, code2, pw]):
            self.logger.error(
                f"결제 환경변수 미설정 - CODE_1: {'있음' if code1 else '없음'}, CODE_2: {'있음' if code2 else '없음'}, PASSWORD: {'있음' if pw else '없음'}"
            )
            return False
        self.logger.info(
            f"결제 환경변수 로드 완료 - 코드1: {code1[:4]}****, 코드2: {code2[:4]}****"
        )

        # step14 선불전자지급수단 입력 필드 탐색
        def step14():
            # 선불전자지급수단 탭 내 input 필드 탐색
            inputs = self.driver.find_elements(
                By.XPATH, "//input[@type='text' or @type='password']"
            )
            visible_inputs = [inp for inp in inputs if inp.is_displayed()]
            self.logger.info(f"visible input 필드 수: {len(visible_inputs)}")
            for i, inp in enumerate(visible_inputs):
                inp_id = inp.get_attribute("id") or ""
                inp_type = inp.get_attribute("type") or ""
                inp_placeholder = inp.get_attribute("placeholder") or ""
                inp_title = inp.get_attribute("title") or ""
                self.logger.info(
                    f"input[{i}]: id={inp_id[-50:]}, type={inp_type}, placeholder={inp_placeholder}, title={inp_title}"
                )

            # 코드 입력 필드 찾기
            code_inputs = [
                inp
                for inp in visible_inputs
                if any(
                    kw
                    in (inp.get_attribute("placeholder") or "")
                    + (inp.get_attribute("title") or "")
                    for kw in ["코드", "번호", "핀", "code", "pin"]
                )
            ]
            pw_inputs = [
                inp for inp in visible_inputs if inp.get_attribute("type") == "password"
            ]

            if len(code_inputs) >= 2:
                self.logger.info(f"코드 입력 필드 {len(code_inputs)}개 발견")
                code_inputs[0].click()
                time.sleep(self.bot.SLEEP_INPUT)
                code_inputs[0].clear()
                code_inputs[0].send_keys(code1)
                self.logger.info(
                    f"코드1 입력 완료 - value 길이: {len(code_inputs[0].get_attribute('value'))}"
                )
                code_inputs[1].click()
                time.sleep(self.bot.SLEEP_INPUT)
                code_inputs[1].clear()
                code_inputs[1].send_keys(code2)
                self.logger.info(
                    f"코드2 입력 완료 - value 길이: {len(code_inputs[1].get_attribute('value'))}"
                )
            else:
                self.logger.warning(
                    f"코드 입력 필드를 placeholder/title로 못 찾음 ({len(code_inputs)}개). visible input 순서대로 시도"
                )
                # 결제 탭 영역의 visible text input 중 password가 아닌 것들
                text_inputs = [
                    inp
                    for inp in visible_inputs
                    if inp.get_attribute("type") == "text" and inp.is_displayed()
                ]
                if len(text_inputs) >= 2:
                    text_inputs[0].click()
                    time.sleep(self.bot.SLEEP_INPUT)
                    text_inputs[0].clear()
                    text_inputs[0].send_keys(code1)
                    self.logger.info(
                        f"코드1 입력 (fallback) - ID: {text_inputs[0].get_attribute('id')[-50:]}"
                    )
                    text_inputs[1].click()
                    time.sleep(self.bot.SLEEP_INPUT)
                    text_inputs[1].clear()
                    text_inputs[1].send_keys(code2)
                    self.logger.info(
                        f"코드2 입력 (fallback) - ID: {text_inputs[1].get_attribute('id')[-50:]}"
                    )

            if pw_inputs:
                pw_inputs[0].click()
                time.sleep(self.bot.SLEEP_INPUT)
                pw_inputs[0].clear()
                pw_inputs[0].send_keys(pw)
                self.logger.info(
                    f"비밀번호 입력 완료 - value 길이: {len(pw_inputs[0].get_attribute('value'))}"
                )

        if not self.bot.run_step(14, "prepaid_input", step14):
            return False

        return True


if __name__ == "__main__":
    start_time = time.time()
    bot = SimpleIrosBot(headless=False)
    try:
        success = bot.process_to_payment()
        if success:
            bot.logger.info("===== 열람 신청 완료. 결제 진행... =====")
            payment = PaymentHandler(bot)
            payment_success = payment.process_payment()

            if payment_success:
                bot.logger.info("===== 결제 완료. 열람/발급 진행... =====")
                issue_success = payment.process_issue()

                if issue_success:
                    bot.logger.info("===== 전체 프로세스 성공 완료 =====")
                else:
                    bot.logger.error("열람/발급 실패")
            else:
                bot.logger.error("결제 실패")
        else:
            bot.logger.error("열람 신청 실패")
    except DuplicatePaymentError:
        bot.logger.warning("중복결제 감지: S3 기존 PDF URL 반환 처리 필요")
    except Exception as e:
        bot.logger.critical(f"치명적 오류[{type(e).__name__}]: {str(e)}")
        bot.save_screenshot("fatal_error")
    finally:
        elapsed = time.time() - start_time
        minutes, seconds = divmod(elapsed, 60)
        bot.logger.info(
            f"총 소요 시간: {int(minutes)}분 {seconds:.1f}초 ({elapsed:.1f}초)"
        )
        bot.logger.info("WebDriver 종료")
        bot.driver.quit()




















