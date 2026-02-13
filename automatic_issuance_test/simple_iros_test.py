import logging
import os
import shutil
import time

from dotenv import load_dotenv
from selenium import webdriver
from selenium.common.exceptions import (
    NoAlertPresentException,
    NoSuchElementException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from webdriver_manager.chrome import ChromeDriverManager

load_dotenv()

class SimpleIrosBot:
    def __init__(self, headless=True):
        """간단한 Selenium 봇 - 최적화 버전"""
        self.timestamp = time.strftime('%Y%m%d_%H%M%S')
        self.session_dir = f"debug_outputs/simple_run_{self.timestamp}"
        os.makedirs(self.session_dir, exist_ok=True)

        # 로거 설정
        self.logger = logging.getLogger(f"IrosBot_{self.timestamp}")
        self.logger.setLevel(logging.INFO)

        # 파일 핸들러 - 세션별 로그 파일
        log_file = os.path.join(self.session_dir, "automation.log")
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setLevel(logging.INFO)

        # 포맷 설정
        formatter = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        file_handler.setFormatter(formatter)
        self.logger.addHandler(file_handler)

        self.logger.info(f"세션 시작: {self.session_dir}")

        # 코드 스냅샷 저장
        shutil.copy(__file__, os.path.join(self.session_dir, "code_snapshot.py"))

        options = Options()
        if headless:
            options.add_argument('--headless=new')
        options.add_argument('--window-size=1920,1080')
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-dev-shm-usage')

        self.driver = webdriver.Chrome(
            service=Service(ChromeDriverManager().install()),
            options=options
        )
        self.wait = WebDriverWait(self.driver, 20)

    def save_screenshot(self, step_name):
        """스크린샷과 HTML 저장"""
        base_path = os.path.join(self.session_dir, step_name)
        self.driver.save_screenshot(f"{base_path}.png")
        with open(f"{base_path}.html", "w", encoding="utf-8") as f:
            f.write(self.driver.page_source)
        self.logger.info(f"스크린샷 저장: {step_name}")
        print(f"  [OK] {step_name} 저장")

    def smart_click(self, element, element_name):
        """다양한 클릭 전략 시도 및 성공 전략 로깅"""
        strategies = [
            ("일반 클릭", lambda e: e.click()),
            ("ActionChains", lambda e: ActionChains(self.driver).move_to_element(e).click().perform()),
            ("JavaScript", lambda e: self.driver.execute_script("arguments[0].click();", e))
        ]

        for strategy_name, action in strategies:
            try:
                action(element)
                self.logger.info(f"클릭 성공: {element_name} -> {strategy_name}")
                print(f"  [SUCCESS_STRATEGY] {element_name} -> {strategy_name} 성공")
                return True
            except Exception as e:
                self.logger.debug(f"클릭 전략 실패: {element_name} -> {strategy_name}: {str(e)}")
                continue

        self.logger.error(f"모든 클릭 전략 실패: {element_name}")
        print(f"  [FAIL] {element_name} 모든 클릭 전략 실패")
        return False

    def click_by_text(self, text, tag="*", element_name=None):
        """텍스트로 요소 찾아 클릭"""
        name = element_name or f"텍스트 '{text}'"
        try:
            element = self.wait.until(EC.presence_of_element_located((By.XPATH, f"//{tag}[contains(text(), '{text}')]")))
            self.logger.info(f"텍스트 요소 발견: {name}")
            return self.smart_click(element, name)
        except TimeoutException:
            self.logger.error(f"텍스트 요소 찾기 실패(타임아웃): {name}")
            print(f"  [FAIL]{name} 찾기 실패")
            return False
        except Exception as e:
            self.logger.error(f"텍스트 요소 찾기 실패: {name} - {str(e)}")
            print(f"  [FAIL]{name} 찾기 실패")
            return False

    def click_by_id(self, element_id, element_name=None):
        """ID로 요소 찾아 클릭"""
        name = element_name or f"ID '{element_id}'"
        try:
            element = self.wait.until(EC.presence_of_element_located((By.ID, element_id)))
            self.logger.info(f"ID 요소 발견: {name}")
            return self.smart_click(element, name)
        except TimeoutException:
            self.logger.error(f"ID 요소 찾기 실패(타임아웃): {name}")
            print(f"  [FAIL]{name} 찾기 실패")
            return False
        except Exception as e:
            self.logger.error(f"ID 요소 찾기 실패: {name} - {str(e)}")
            print(f"  [FAIL]{name} 찾기 실패")
            return False

    def wait_for_loading(self):
        """로딩 바 사라질 때까지 대기"""
        try:
            self.wait.until(EC.invisibility_of_element_located((By.ID, "___processbar2")))
            return True
        except Exception:
            return True

    def preprocess_address(self, address):
        """IROS 검색용 주소 전처리 - 괄호 안 내용 제거"""
        import re
        # 괄호 안의 내용 제거 (법정동명, 건물명 등)
        # 예: "서울특별시 중구 동호로33길 15, 6층604호 (오장동,오렌지카운티을지로)"
        #  -> "서울특별시 중구 동호로33길 15, 6층604호"
        # 주소 API 넣게 되면 전처리 로직 삭제 가능성 있음
        cleaned = re.sub(r'\s*\([^)]*\)', '', address)
        self.logger.info(f"주소 전처리 - 원본: {address}")
        self.logger.info(f"주소 전처리 - 결과: {cleaned}")
        print(f"  [ADDRESS] 원본: {address}")
        print(f"  [ADDRESS] 전처리 후: {cleaned}")
        return cleaned.strip()

    def verify(self, step_name, check_fn, fail_msg):
        """동작 결과 검증. 실패 시 스크린샷 저장 후 False 반환"""
        if check_fn():
            print(f"  [VERIFY OK] {step_name}")
            return True
        print(f"  [VERIFY FAIL] {step_name}: {fail_msg}")
        self.save_screenshot(f"FAIL_{step_name}")
        return False

    def run_step(self, step_num, step_name, action_fn, verify_fn=None, verify_msg=""):
        """단계 실행 + 항상 스크린샷 저장. 실패 시 False 반환"""
        self.logger.info(f"=== Step {step_num} 시작: {step_name} ===")
        print(f"\n[{step_num}] {step_name}")
        try:
            action_fn()
        except TimeoutException as e:
            self.logger.error(f"Step {step_num} 타임아웃: {step_name} - {str(e)}")
            print(f"  [EXCEPTION] {step_name}: {e}")
            self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
            return False
        except NoSuchElementException as e:
            self.logger.error(f"Step {step_num} 요소 없음: {step_name} - {str(e)}")
            print(f"  [EXCEPTION] {step_name}: {e}")
            self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
            return False
        except WebDriverException as e:
            self.logger.error(f"Step {step_num} WebDriver 오류: {step_name} - {str(e)}")
            print(f"  [EXCEPTION] {step_name}: {e}")
            self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
            return False
        except Exception as e:
            self.logger.error(f"Step {step_num} 예외 발생: {step_name} - {str(e)}")
            print(f"  [EXCEPTION] {step_name}: {e}")
            self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
            return False

        if verify_fn:
            if not verify_fn():
                self.logger.error(f"Step {step_num} 검증 실패: {verify_msg}")
                print(f"  [VERIFY FAIL] {verify_msg}")
                self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
                return False
            self.logger.info(f"Step {step_num} 검증 성공: {verify_msg}")
            print(f"  [VERIFY OK] {verify_msg}")

        self.logger.info(f"Step {step_num} 완료: {step_name}")
        self.save_screenshot(f"step{step_num}_{step_name}")
        return True

    def process_to_payment(self, address="서울특별시 종로구 숭인동 296-19 삼전솔하임2차 6층601호"):
        """주소 입력부터 결제 버튼 클릭 직후까지 수행"""
        self.logger.info(f"===== process_to_payment 시작 - 주소: {address} =====")
        print(f"\n{'='*60}\nIROS 결제 단계 진입 프로세스 시작\n{'='*60}")

        # 1단계: 메인 페이지 접속
        def step1():
            self.driver.get("https://www.iros.go.kr/index.jsp")
            time.sleep(3)
        if not self.run_step(1, "main_page", step1,
            lambda: "iros" in self.driver.current_url,
            "URL에 iros 포함 확인"):
            return False

        # 2단계: 열람·발급 메뉴 이동
        def step2():
            self.click_by_text("열람", "span", "열람 드롭다운")
            time.sleep(1)
            self.click_by_text("열람·발급", "a", "부동산 열람·발급 메뉴")
            self.wait_for_loading()
            time.sleep(2)
        if not self.run_step(2, "issue_page", step2,
            lambda: len(self.driver.find_elements(By.XPATH, "//input[@placeholder='지번 또는 도로명 주소 입력']")) > 0,
            "주소 입력란 존재 확인"):
            return False

        # 3단계: 주소 입력 및 검색
        def step3():
            # 주소 전처리 (괄호 안 내용 제거)
            cleaned_address = self.preprocess_address(address)
            addr_input = self.wait.until(EC.presence_of_element_located(
                (By.XPATH, "//input[@placeholder='지번 또는 도로명 주소 입력']")))
            addr_input.click()
            addr_input.send_keys(cleaned_address + Keys.RETURN)
            time.sleep(5)
        def verify3():
            rows = self.driver.find_elements(By.XPATH, "//table//tbody/tr")
            if len(rows) > 0:
                print(f"  검색 결과: {len(rows)}건")
                return True
            return False
        if not self.run_step(3, "search_result", step3, verify3,
            "검색 결과 테이블 존재 확인"):
            return False

        # 4단계: 첫 번째 부동산 선택
        def step4():
            # self.driver.execute_script("window.scrollTo(0, 500);")  # 스크롤 제거 - 페이지 초기화 유발 가능성
            checkboxes = self.driver.find_elements(By.XPATH, "//table//tbody//input[@type='checkbox']")
            if checkboxes:
                self.smart_click(checkboxes[0], "첫 번째 부동산 체크박스")
                time.sleep(1)
        if not self.run_step(4, "property_selected", step4,
            lambda: any(cb.is_selected() for cb in self.driver.find_elements(By.XPATH, "//table//tbody//input[@type='checkbox']")),
            "체크박스 선택 상태 확인"):
            return False

        # 5단계: 다음 → 소재지번 선택 페이지
        def step5():
            self.click_by_id("mf_wfm_potal_main_wfm_content_btn_next", "하단 '다음' 버튼")
            self.wait_for_loading()
            time.sleep(3)
        if not self.run_step(5, "location_page", step5,
            lambda: len(self.driver.find_elements(By.XPATH, "//*[contains(text(), '소재지번')]")) > 0,
            "소재지번 선택 페이지 확인"):
            return False

        # 6단계: 소재지번 행 클릭으로 선택 (grd_loc_srch_rslt 그리드 지정)
        LOC_GRID = "mf_wfm_potal_main_wfm_content_grd_loc_srch_rslt"
        LOC_CB_ID = f"G_{LOC_GRID}___checkbox_chk_sel_0"
        def step6():
            loc_row = self.wait.until(EC.presence_of_element_located(
                (By.CSS_SELECTOR, f"#{LOC_GRID} tbody tr.grid_body_row td:nth-child(2)")))
            self.smart_click(loc_row, "소재지번 첫 번째 행")
            time.sleep(1)
        def verify6():
            cb = self.driver.find_elements(By.ID, LOC_CB_ID)
            if cb and cb[0].is_selected():
                return True
            # is_selected() 안 먹힐 수 있으니 checked 속성도 확인
            if cb and cb[0].get_attribute("checked"):
                return True
            return False
        if not self.run_step(6, "location_selected", step6, verify6,
            "소재지번 체크박스 선택 상태 확인"):
            return False

        # 7단계: 다음 → 발급 옵션 페이지
        def step7():
            next_btns = self.driver.find_elements(By.XPATH, "//a[contains(@class, 'btn') and contains(@class, 'solid') and contains(text(), '다음')]")
            if next_btns:
                self.smart_click(next_btns[-1], "'다음' 버튼")
            self.wait_for_loading()
            time.sleep(4)
        def verify7():
            # 정확한 팝업 문구로 체크 (안내문구 오탐 방지)
            popups = self.driver.find_elements(By.XPATH, "//*[contains(text(), '열람발급할 부동산을 선택하시기 바랍니다')]")
            if popups:
                print("  부동산 미선택 팝업 감지!")
                return False
            # 발급 옵션 페이지 진입 확인
            if len(self.driver.find_elements(By.XPATH, "//*[contains(text(), '용도')]")) > 0:
                return True
            print("  발급 옵션 페이지가 아님")
            return False
        if not self.run_step(7, "issue_options", step7, verify7,
            "발급 옵션 페이지 진입 확인"):
            return False

        # 8단계: 용도 페이지에서 공동담보/전세목록, 매매목록 체크 + 다음
        CB_JDGB = "mf_wfm_potal_main_wfm_content_chk_rgs_mttr_cls_input_0"
        CB_TRADE = "mf_wfm_potal_main_wfm_content_chk_rgs_mttr_cls_input_1"
        def step8():
            for cb_id, name in [(CB_JDGB, "공동담보/전세목록"), (CB_TRADE, "매매목록")]:
                cb = self.driver.find_element(By.ID, cb_id)
                if not cb.is_selected():
                    self.smart_click(cb, name)
                    time.sleep(0.5)
            self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(1)
            next_btns = self.driver.find_elements(By.XPATH, "//a[contains(@class, 'btn') and contains(@class, 'solid') and contains(text(), '다음')]")
            if next_btns:
                self.smart_click(next_btns[-1], "'다음' 버튼")
            self.wait_for_loading()
            time.sleep(4)
        def verify8():
            if len(self.driver.find_elements(By.XPATH, "//*[contains(text(), '공개여부')]")) > 0:
                return True
            print("  주민번호 공개여부 페이지가 아님")
            return False
        if not self.run_step(8, "detail_options_page", step8, verify8,
            "공동담보/매매/주민번호 공개여부 페이지 진입 확인"):
            return False

        # 9단계: 공동담보/매매목록 있으면 전부 체크 + 주민번호 공개여부 → 다음
        def step9():
            # 공동담보/매매목록 테이블 체크박스 전부 체크
            detail_cbs = self.driver.find_elements(By.XPATH,
                "//input[@type='checkbox' and contains(@class, 'w2grid_embedded_check')]")
            checked_count = 0
            for cb in detail_cbs:
                if not cb.is_selected():
                    self.smart_click(cb, "공동담보/매매 항목")
                    checked_count += 1
                    time.sleep(0.3)
            print(f"  공동담보/매매 체크: {checked_count}건 신규 체크")
            self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(2)
            next_btns = self.driver.find_elements(By.XPATH, "//a[contains(@class, 'btn') and contains(@class, 'solid') and contains(text(), '다음')]")
            if next_btns:
                self.smart_click(next_btns[-1], "'다음' 버튼")
            self.wait_for_loading()
            time.sleep(5)
        def verify9():
            # 결제대상 확인 페이지 진입 확인
            if len(self.driver.find_elements(By.XPATH, "//*[contains(text(), '결제대상 확인')]")) > 0:
                return True
            print("  결제대상 확인 페이지가 아님")
            return False
        if not self.run_step(9, "before_payment", step9, verify9,
            "결제대상 확인 페이지 진입 확인"):
            return False

        self.logger.info("===== process_to_payment 성공 완료 =====")
        print("\n[SUCCESS] 결제 직전까지 완료 (결제대상 확인 페이지)")
        return True

    def run_test(self):
        """테스트 실행 메인"""
        try:
            success = self.process_to_payment()
            if success:
                print(f"\n{'='*60}\n전체 테스트 성공! 결과는 {self.session_dir} 확인\n{'='*60}")
            else:
                print("\n!!! 테스트 실패")
        except Exception as e:
            print(f"\n!!! 치명적 오류: {e}")
            self.save_screenshot("fatal_error")
        finally:
            self.driver.quit()

class PaymentHandler:
    """결제 버튼 클릭 후 로그인 → 결제 완료까지 처리"""

    def __init__(self, bot):
        """SimpleIrosBot 인스턴스를 받아서 driver/wait 등을 공유"""
        self.bot = bot
        self.driver = bot.driver
        self.wait = bot.wait
        self.logger = bot.logger
        self.logger.info("PaymentHandler 초기화 완료")

    def find_visible(self, xpath):
        """xpath에 매칭되는 요소 중 visible한 첫 번째 반환, 없으면 None"""
        elements = self.driver.find_elements(By.XPATH, xpath)
        for el in elements:
            if el.is_displayed():
                return el
        return None

    def is_login_modal_open(self):
        """로그인 모달이 떠있는지 확인 — visible 요소가 하나라도 있으면 True"""
        time.sleep(1)
        modal = self.find_visible(
            "//input[contains(@id, 'popup_user_id') and contains(@id, '___input')]")
        if modal:
            print(f"  [DEBUG] 로그인 모달 감지: True (ID: {modal.get_attribute('id')})")
            return True
        print("  [DEBUG] 로그인 모달 없음")
        return False

    def login(self, phone=None, password=None):
        """비회원 로그인 수행. 인자 없으면 환경변수에서 읽음"""
        self.logger.info("로그인 프로세스 시작")
        phone = phone or os.environ.get("IROS_PHONE_NUMBER")
        password = password or os.environ.get("IROS_TEMPORARY_PASSWORD")

        if not phone or not password:
            self.logger.error(f"환경변수 미설정 - IROS_PHONE_NUMBER: {'있음' if phone else '없음'}, IROS_TEMPORARY_PASSWORD: {'있음' if password else '없음'}")
            print(f"  [FAIL] 환경변수 미설정 - IROS_PHONE_NUMBER: {'있음' if phone else '없음'}, IROS_TEMPORARY_PASSWORD: {'있음' if password else '없음'}")
            return False
        self.logger.info(f"환경변수 로드 완료 - 전화번호: {phone[:3]}****{phone[-4:]}")
        print(f"  [OK] 환경변수 로드 완료 - 전화번호: {phone[:3]}****{phone[-4:]}")

        # 전화번호 입력
        phone_input = self.find_visible(
            "//input[contains(@id, 'popup_nmbr_telnum') and contains(@id, '___input')]")
        if not phone_input:
            self.logger.error("전화번호 필드를 찾을 수 없음")
            print("  [FAIL] 전화번호 필드를 찾을 수 없음")
            self.bot.save_screenshot("FAIL_login_phone_input")
            return False
        self.logger.info(f"전화번호 필드 발견 - ID: {phone_input.get_attribute('id')}")
        print(f"  [DEBUG] 전화번호 필드 ID: {phone_input.get_attribute('id')}")
        phone_input.click()
        time.sleep(0.3)
        phone_input.clear()
        phone_input.send_keys(phone)
        actual_val = phone_input.get_attribute('value')
        print(f"  [OK] 전화번호 입력 완료 - value: {actual_val[:3]}**** (길이: {len(actual_val)})")

        # 비밀번호 입력 (숫자 4자리)
        pw_input = self.find_visible("//input[contains(@id, 'popup_nmbr_pw')]")
        if not pw_input:
            pw_fields = self.driver.find_elements(By.XPATH, "//input[contains(@id, 'popup_nmbr_pw')]")
            pw_input = pw_fields[0] if pw_fields else None
        if not pw_input:
            self.logger.error("비밀번호 필드를 찾을 수 없음")
            print("  [FAIL] 비밀번호 필드를 찾을 수 없음")
            self.bot.save_screenshot("FAIL_login_pw_input")
            return False
        self.logger.info(f"비밀번호 필드 발견 - ID: {pw_input.get_attribute('id')}")
        print(f"  [DEBUG] 비밀번호 필드 ID: {pw_input.get_attribute('id')}, type: {pw_input.get_attribute('type')}")
        pw_input.click()
        time.sleep(0.3)
        pw_input.clear()
        pw_input.send_keys(password)
        actual_pw = pw_input.get_attribute('value')
        print(f"  [OK] 비밀번호 입력 완료 - value 길이: {len(actual_pw)}")

        self.bot.save_screenshot("login_after_input")

        # 비회원 로그인 버튼 클릭 (btn_popup_nmbr_login)
        login_btn = self.find_visible(
            "//input[contains(@id, 'btn_popup_nmbr_login')]")
        if not login_btn:
            self.logger.error("비회원 로그인 버튼을 찾을 수 없음")
            print("  [FAIL] 비회원 로그인 버튼을 찾을 수 없음")
            self.bot.save_screenshot("FAIL_login_btn")
            return False
        self.logger.info(f"로그인 버튼 클릭 - ID: {login_btn.get_attribute('id')}")
        print(f"  [DEBUG] 로그인 버튼 ID: {login_btn.get_attribute('id')}")
        self.bot.smart_click(login_btn, "비회원 로그인 버튼")
        time.sleep(3)

        # 브라우저 alert 체크 (TOUCHENEX 등 보안 프로그램 alert)
        try:
            alert = self.driver.switch_to.alert
            alert_text = alert.text
            print(f"  [ALERT] {alert_text}")
            alert.accept()
            time.sleep(2)
        except Exception:
            pass

        self.bot.save_screenshot("login_after_submit")

        # WebSquare DOM 팝업 처리 — 정보 확인 or 에러 팝업
        confirm_popup = self.find_visible("//*[contains(., '숙지하시기 바랍니다')]")
        error_popup = self.find_visible("//*[contains(., '일치하지 않습니다')]")

        if confirm_popup:
            self.logger.info("비회원 로그인 정보 확인 팝업 감지")
            print("  [OK] 비회원 로그인 정보 확인 팝업 감지")
            # btn_confirm2 = 확인 버튼 (btn_confirm1 = 취소일 수 있음)
            confirm_btn = self.find_visible("//a[contains(@id, 'btn_confirm2')]") \
                       or self.find_visible("//a[contains(@id, 'btn_confirm')]")
            if confirm_btn:
                print(f"  [DEBUG] 확인 버튼 ID: {confirm_btn.get_attribute('id')}")
                self.bot.smart_click(confirm_btn, "확인 버튼")
                time.sleep(3)
            else:
                print("  [WARN] 확인 버튼을 찾을 수 없음")
            self.bot.save_screenshot("login_confirmed")
        elif error_popup:
            self.logger.error(f"로그인 실패 팝업: {error_popup.text}")
            print(f"  [FAIL] 로그인 실패 팝업: {error_popup.text}")
            confirm_btn = self.find_visible("//a[contains(@id, 'btn_confirm')]")
            if confirm_btn:
                self.bot.smart_click(confirm_btn, "에러 팝업 확인 버튼")
            self.bot.save_screenshot("FAIL_login_error")
            return False

        # 로그인 모달이 사라졌으면 성공
        if not self.is_login_modal_open():
            self.logger.info("비회원 로그인 성공!")
            print("  [OK] 비회원 로그인 성공!")
            return True

        self.logger.error("로그인 실패 - 모달이 여전히 열려있음")
        print("  [FAIL] 로그인 실패 - 모달이 여전히 열려있음")
        self.bot.save_screenshot("FAIL_login_modal_still_open")
        return False

    def process_payment(self):
        """결제 버튼 클릭 후 로그인 분기 → 결제 완료 (step10~)"""
        self.logger.info("===== process_payment 시작 =====")
        print(f"\n{'='*60}\n결제 프로세스 시작\n{'='*60}")

        # 10단계: 결제 버튼 클릭
        def step10():
            self.bot.click_by_id("mf_wfm_potal_main_wfm_content_btn_bpay", "결제 버튼")
            time.sleep(3)
            try:
                alert = self.driver.switch_to.alert
                print(f"  [ALERT] {alert.text}")
                alert.accept()
                time.sleep(3)
            except Exception:
                pass
            time.sleep(2)
        if not self.bot.run_step(10, "payment_click", step10):
            return False

        # 11단계: 로그인
        def step11():
            if self.is_login_modal_open():
                print("  로그인 모달 감지 → 비회원 로그인 시도")
                if not self.login():
                    raise Exception("로그인 실패")
            else:
                print("  이미 로그인 상태 → 로그인 스킵")
        if not self.bot.run_step(11, "login", step11):
            return False

        # 12단계: 결제 페이지 진입 확인
        def step12():
            time.sleep(3)
        def verify12():
            return len(self.driver.find_elements(By.XPATH, "//*[contains(text(), '결제 요약정보')]")) > 0
        if not self.bot.run_step(12, "payment_page", step12, verify12,
            "결제 페이지 진입 확인"):
            return False

        # 13단계: 선불전자지급수단 탭 클릭
        TAB_PP_ID = "mf_wfm_potal_main_wfm_content_tac_bpay_mthd_tab_tab_pp_tabHTML"
        def step13():
            self.bot.click_by_id(TAB_PP_ID, "선불전자지급수단 탭")
            time.sleep(3)
        if not self.bot.run_step(13, "prepaid_tab", step13):
            return False

        # 14단계: 코드 및 비밀번호 입력
        if not self.enter_prepaid_and_pay():
            return False

        # 15단계: 약관 전체 동의
        AGREE_IDS = [
            "mf_wfm_potal_main_wfm_content_chk_whl_agree_input_0",
            "mf_wfm_potal_main_wfm_content_chk_base_agree_input_0",
            "mf_wfm_potal_main_wfm_content_chk_pg_trms1_agree_input_0",
            "mf_wfm_potal_main_wfm_content_chk_pg_trms2_agree_input_0",
            "mf_wfm_potal_main_wfm_content_chk_pg_trms3_agree_input_0",
            "mf_wfm_potal_main_wfm_content_chk_pg_trms4_agree_input_0",
        ]
        def step15():
            self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(1)
            # 전체 동의 먼저 클릭
            whl = self.driver.find_elements(By.ID, AGREE_IDS[0])
            if whl and not whl[0].is_selected():
                self.bot.smart_click(whl[0], "전체 동의 체크박스")
                time.sleep(1)
            # 개별 체크 안 된 것 보완
            for agree_id in AGREE_IDS[1:]:
                cb = self.driver.find_elements(By.ID, agree_id)
                if cb and not cb[0].is_selected():
                    self.bot.smart_click(cb[0], f"약관 동의 ({agree_id.split('_')[-2]})")
                    time.sleep(0.3)
        def verify15():
            for agree_id in AGREE_IDS[1:]:
                cb = self.driver.find_elements(By.ID, agree_id)
                if not cb or not cb[0].is_selected():
                    print(f"  미체크: {agree_id}")
                    return False
            return True
        if not self.bot.run_step(15, "agree_all", step15, verify15,
            "약관 전체 동의 확인"):
            return False

        # 16단계: 결제하기 버튼 클릭
        def step16():
            pay_btn = self.driver.find_element(By.ID, "mf_wfm_potal_main_wfm_content_btn_bpay")
            self.bot.smart_click(pay_btn, "결제하기 버튼")
            time.sleep(5)
            # 알림/확인 팝업 처리
            try:
                alert = self.driver.switch_to.alert
                print(f"  [ALERT] {alert.text}")
                alert.accept()
                time.sleep(3)
            except Exception:
                pass
            # WebSquare 확인 팝업 처리 ("수수료 결제를 요청하시겠습니까?")
            confirm = self.find_visible("//*[contains(., '요청하시겠습니까') or contains(., '결제하시겠습니까') or contains(., '결제를 진행')]")
            if confirm:
                print("  [OK] 결제 확인 팝업 감지")
                confirm_btn = self.find_visible("//a[contains(@id, 'btn_confirm2')]")
                if confirm_btn:
                    self.bot.smart_click(confirm_btn, "결제 확인 버튼")
                    time.sleep(5)
        if not self.bot.run_step(16, "pay_submit", step16):
            return False

        # 17단계: 결제 완료 팝업 확인 버튼 클릭
        def step17():
            time.sleep(5)
            print("  [INFO] 결제 완료 팝업 확인 버튼 탐색 시작")

            # 팝업 확인 버튼은 <input type="button" value="확인"> 형태
            # ID 패턴: *_wframe_btn_cfrm
            confirm_btn = self.find_visible("//input[@type='button' and contains(@id, '_wframe_btn_cfrm') and @value='확인']")

            if confirm_btn:
                btn_id = confirm_btn.get_attribute('id')
                print(f"  [OK] 결제 완료 확인 버튼 발견 - ID: {btn_id}")
                self.bot.smart_click(confirm_btn, "결제 완료 팝업 확인 버튼")
                time.sleep(3)
            else:
                print("  [WARN] 확인 버튼을 찾지 못했습니다")

        if not self.bot.run_step(17, "close_payment_popup", step17):
            return False

        self.logger.info("===== process_payment 성공 완료 =====")
        print("\n[SUCCESS] 결제 프로세스 완료")
        return True

    def process_issue(self):
        """결제 완료 후 열람/발급 → 다운로드/저장 (step18~)"""
        self.logger.info("===== process_issue 시작 =====")
        print(f"\n{'='*60}\n열람/발급 프로세스 시작\n{'='*60}")

        # 18단계: 미열람 항목 선택
        GRID_ID = "mf_wfm_potal_main_wfm_content_grd_nview_nissue_list"
        CHECKBOX_ID = f"G_{GRID_ID}___checkbox_chk_sel_0"

        def step18():
            time.sleep(3)
            # 첫 번째 미열람 항목 체크박스 클릭
            checkbox = self.driver.find_element(By.ID, CHECKBOX_ID)
            self.bot.smart_click(checkbox, "첫 번째 미열람 항목 체크박스")
            time.sleep(1)

        def verify18():
            cb = self.driver.find_elements(By.ID, CHECKBOX_ID)
            if cb and cb[0].is_selected():
                return True
            # checked 속성도 확인
            if cb and cb[0].get_attribute("checked"):
                return True
            return False

        if not self.bot.run_step(18, "select_unviewed_item", step18, verify18,
            "미열람 항목 선택 확인"):
            return False

        # 19단계: 열람 버튼 클릭
        def step19():
            self.bot.click_by_id("btn_issue", "열람 버튼")
            time.sleep(5)
            # alert 처리
            try:
                alert = self.driver.switch_to.alert
                print(f"  [ALERT] {alert.text}")
                alert.accept()
                time.sleep(3)
            except Exception:
                pass

        if not self.bot.run_step(19, "click_issue_button", step19):
            return False

        # 20단계: 열람 팝업에서 저장 버튼 클릭
        def step20():
            time.sleep(3)
            print("  [INFO] 열람 팝업 저장 버튼 탐색 시작")

            # 저장 버튼은 <input type="button" value="저장"> 형태
            # ID 패턴: *popup*_wframe_btn_download
            save_btn = self.find_visible(
                "//input[@type='button' and contains(@id, '_wframe_btn_download') and @value='저장']")

            if save_btn:
                btn_id = save_btn.get_attribute('id')
                print(f"  [OK] 저장 버튼 발견 - ID: {btn_id}")
                self.bot.smart_click(save_btn, "저장 버튼")
                time.sleep(3)

                # 다운로드 시작 후 추가 대기
                print("  [OK] 파일 다운로드 시작")
                time.sleep(2)
            else:
                print("  [WARN] 저장 버튼을 찾지 못했습니다")

        if not self.bot.run_step(20, "download_pdf", step20):
            return False

        self.logger.info("===== process_issue 성공 완료 =====")
        print("\n[SUCCESS] 열람/발급 프로세스 완료")
        return True

    def enter_prepaid_and_pay(self):
        """선불전자지급수단 코드/비밀번호 입력 후 결제 (step14~)"""
        self.logger.info("enter_prepaid_and_pay 시작")
        code1 = os.environ.get("PAYMENT_CODE_1")
        code2 = os.environ.get("PAYMENT_CODE_2")
        pw = os.environ.get("PREPAYMENT_PASSWORD")

        if not all([code1, code2, pw]):
            self.logger.error(f"결제 환경변수 미설정 - CODE_1: {'있음' if code1 else '없음'}, CODE_2: {'있음' if code2 else '없음'}, PASSWORD: {'있음' if pw else '없음'}")
            print(f"  [FAIL] 환경변수 미설정 - CODE_1: {'있음' if code1 else '없음'}, CODE_2: {'있음' if code2 else '없음'}, PASSWORD: {'있음' if pw else '없음'}")
            return False
        self.logger.info(f"결제 환경변수 로드 완료 - 코드1: {code1[:4]}****, 코드2: {code2[:4]}****")
        print(f"  [OK] 결제 환경변수 로드 완료 - 코드1: {code1[:4]}****, 코드2: {code2[:4]}****")

        # step13 HTML에서 input 필드 탐색 (디버깅용)
        def step14():
            # 선불전자지급수단 탭 내 input 필드 탐색
            inputs = self.driver.find_elements(By.XPATH,
                "//input[@type='text' or @type='password']")
            visible_inputs = [inp for inp in inputs if inp.is_displayed()]
            print(f"  [DEBUG] visible input 필드 수: {len(visible_inputs)}")
            for i, inp in enumerate(visible_inputs):
                inp_id = inp.get_attribute('id') or ''
                inp_type = inp.get_attribute('type') or ''
                inp_placeholder = inp.get_attribute('placeholder') or ''
                inp_title = inp.get_attribute('title') or ''
                print(f"  [DEBUG] input[{i}]: id={inp_id[-50:]}, type={inp_type}, placeholder={inp_placeholder}, title={inp_title}")

            # 코드 입력 필드 찾기 (placeholder 또는 title로)
            code_inputs = [inp for inp in visible_inputs
                if any(kw in (inp.get_attribute('placeholder') or '') + (inp.get_attribute('title') or '')
                    for kw in ['코드', '번호', '핀', 'code', 'pin'])]
            pw_inputs = [inp for inp in visible_inputs if inp.get_attribute('type') == 'password']

            if len(code_inputs) >= 2:
                print(f"  [OK] 코드 입력 필드 {len(code_inputs)}개 발견")
                code_inputs[0].click()
                time.sleep(0.3)
                code_inputs[0].clear()
                code_inputs[0].send_keys(code1)
                print(f"  [OK] 코드1 입력 완료 - value 길이: {len(code_inputs[0].get_attribute('value'))}")
                code_inputs[1].click()
                time.sleep(0.3)
                code_inputs[1].clear()
                code_inputs[1].send_keys(code2)
                print(f"  [OK] 코드2 입력 완료 - value 길이: {len(code_inputs[1].get_attribute('value'))}")
            else:
                print(f"  [WARN] 코드 입력 필드를 placeholder/title로 못 찾음 ({len(code_inputs)}개). visible input 순서대로 시도")
                # 결제 탭 영역의 visible text input 중 password가 아닌 것들
                text_inputs = [inp for inp in visible_inputs
                    if inp.get_attribute('type') == 'text' and inp.is_displayed()]
                if len(text_inputs) >= 2:
                    text_inputs[0].click()
                    time.sleep(0.3)
                    text_inputs[0].clear()
                    text_inputs[0].send_keys(code1)
                    print(f"  [OK] 코드1 입력 (fallback) - ID: {text_inputs[0].get_attribute('id')[-50:]}")
                    text_inputs[1].click()
                    time.sleep(0.3)
                    text_inputs[1].clear()
                    text_inputs[1].send_keys(code2)
                    print(f"  [OK] 코드2 입력 (fallback) - ID: {text_inputs[1].get_attribute('id')[-50:]}")

            if pw_inputs:
                pw_inputs[0].click()
                time.sleep(0.3)
                pw_inputs[0].clear()
                pw_inputs[0].send_keys(pw)
                print(f"  [OK] 비밀번호 입력 완료 - value 길이: {len(pw_inputs[0].get_attribute('value'))}")

        if not self.bot.run_step(14, "prepaid_input", step14):
            return False

        return True


if __name__ == "__main__":
    bot = SimpleIrosBot(headless=True)
    try:
        success = bot.process_to_payment()
        if success:
            bot.logger.info("열람 신청 완료 - 결제 진행")
            print(f"\n{'='*60}\n열람 신청 완료. 결제 진행...\n{'='*60}")
            payment = PaymentHandler(bot)
            payment_success = payment.process_payment()

            if payment_success:
                bot.logger.info("결제 완료 - 열람/발급 진행")
                print(f"\n{'='*60}\n결제 완료. 열람/발급 진행...\n{'='*60}")
                issue_success = payment.process_issue()

                if issue_success:
                    bot.logger.info("===== 전체 프로세스 성공 완료 =====")
                    print(f"\n{'='*60}\n전체 프로세스 완료!\n{'='*60}")
                else:
                    bot.logger.error("열람/발급 실패")
                    print("\n!!! 열람/발급 실패")
            else:
                bot.logger.error("결제 실패")
                print("\n!!! 결제 실패")
        else:
            bot.logger.error("열람 신청 실패")
            print("\n!!! 열람 신청 실패")
    except TimeoutException as e:
        bot.logger.critical(f"치명적 오류(타임아웃): {str(e)}")
        print(f"\n!!! 치명적 오류: {e}")
        bot.save_screenshot("fatal_error")
    except NoSuchElementException as e:
        bot.logger.critical(f"치명적 오류(요소 없음): {str(e)}")
        print(f"\n!!! 치명적 오류: {e}")
        bot.save_screenshot("fatal_error")
    except WebDriverException as e:
        bot.logger.critical(f"치명적 오류(WebDriver): {str(e)}")
        print(f"\n!!! 치명적 오류: {e}")
        bot.save_screenshot("fatal_error")
    except Exception as e:
        bot.logger.critical(f"치명적 오류(예상치 못한 예외): {str(e)}")
        print(f"\n!!! 치명적 오류: {e}")
        bot.save_screenshot("fatal_error")
    finally:
        bot.logger.info("WebDriver 종료")
        bot.driver.quit()