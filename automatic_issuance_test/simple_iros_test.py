import os
import time
import shutil
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.service import Service

class SimpleIrosBot:
    def __init__(self, headless=True):
        """간단한 Selenium 봇 - 최적화 버전"""
        self.timestamp = time.strftime('%Y%m%d_%H%M%S')
        self.session_dir = f"debug_outputs/simple_run_{self.timestamp}"
        os.makedirs(self.session_dir, exist_ok=True)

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
                print(f"  [SUCCESS_STRATEGY] {element_name} -> {strategy_name} 성공")
                return True
            except:
                continue
            
        print(f"  [FAIL] {element_name} 모든 클릭 전략 실패")
        return False

    def click_by_text(self, text, tag="*", element_name=None):
        """텍스트로 요소 찾아 클릭"""
        name = element_name or f"텍스트 '{text}'"
        try:
            element = self.wait.until(EC.presence_of_element_located((By.XPATH, f"//{tag}[contains(text(), '{text}')]")))
            return self.smart_click(element, name)
        except Exception as e:
            print(f"  [FAIL]{name} 찾기 실패")
            return False

    def click_by_id(self, element_id, element_name=None):
        """ID로 요소 찾아 클릭"""
        name = element_name or f"ID '{element_id}'"
        try:
            element = self.wait.until(EC.presence_of_element_located((By.ID, element_id)))
            return self.smart_click(element, name)
        except Exception as e:
            print(f"  [FAIL]{name} 찾기 실패")
            return False

    def wait_for_loading(self):
        """로딩 바 사라질 때까지 대기"""
        try:
            self.wait.until(EC.invisibility_of_element_located((By.ID, "___processbar2")))
            return True
        except:
            return True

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
        print(f"\n[{step_num}] {step_name}")
        try:
            action_fn()
        except Exception as e:
            print(f"  [EXCEPTION] {step_name}: {e}")
            self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
            return False

        if verify_fn:
            if not verify_fn():
                print(f"  [VERIFY FAIL] {verify_msg}")
                self.save_screenshot(f"FAIL_step{step_num}_{step_name}")
                return False
            print(f"  [VERIFY OK] {verify_msg}")

        self.save_screenshot(f"step{step_num}_{step_name}")
        return True

    def process_to_payment(self, address="서울특별시 중구 황학동 1572 동광팰리스 제3층 304호"):
        """주소 입력부터 결제 버튼 클릭 직후까지 수행"""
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
            addr_input = self.wait.until(EC.presence_of_element_located(
                (By.XPATH, "//input[@placeholder='지번 또는 도로명 주소 입력']")))
            addr_input.click()
            addr_input.send_keys(address + Keys.RETURN)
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
            self.driver.execute_script("window.scrollTo(0, 500);")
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

        # 10단계: 결제 버튼 클릭
        def step10():
            self.click_by_id("mf_wfm_potal_main_wfm_content_btn_bpay", "결제 버튼")
            time.sleep(3)
            # 알림창(로그인 필요 등) 처리
            try:
                alert = self.driver.switch_to.alert
                print(f"  [ALERT] 팝업: {alert.text}")
                alert.accept()
                time.sleep(3)
            except:
                pass
        if not self.run_step(10, "after_payment", step10):
            return False

        print("\n[SUCCESS] 결제 프로세스 진입 완료")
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

if __name__ == "__main__":
    bot = SimpleIrosBot(headless=True)
    bot.run_test()