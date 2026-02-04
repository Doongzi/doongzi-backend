import os
import time
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.action_chains import ActionChains
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.service import Service

class SimpleIrosBot:
    def __init__(self, headless=True):
        """간단한 Selenium 봇 - 최소한의 설정"""
        # 디버그 디렉토리 생성
        self.timestamp = time.strftime('%Y%m%d_%H%M%S')
        self.session_dir = f"debug_outputs/simple_run_{self.timestamp}"
        os.makedirs(self.session_dir, exist_ok=True)

        # 기본 Chrome 옵션만 설정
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
        print(f"  ✓ {step_name} 저장")

    def click_element_by_text(self, text, tag="a"):
        """텍스트로 요소 찾아서 클릭"""
        try:
            element = self.wait.until(
                EC.element_to_be_clickable((By.XPATH, f"//{tag}[contains(text(), '{text}')]"))
            )
            # 일반 클릭 시도
            try:
                element.click()
                print(f"  ✓ '{text}' 클릭 성공 (일반 클릭)")
                return True
            except:
                # ActionChains로 재시도
                ActionChains(self.driver).move_to_element(element).click().perform()
                print(f"  ✓ '{text}' 클릭 성공 (ActionChains)")
                return True
        except Exception as e:
            print(f"  ✗ '{text}' 클릭 실패: {e}")
            return False

    def click_element_by_id(self, element_id):
        """ID로 요소 찾아서 클릭"""
        try:
            element = self.wait.until(
                EC.element_to_be_clickable((By.ID, element_id))
            )
            # 일반 클릭 시도
            try:
                element.click()
                print(f"  ✓ ID '{element_id}' 클릭 성공 (일반 클릭)")
                return True
            except:
                # JavaScript 클릭으로 재시도
                self.driver.execute_script("arguments[0].click();", element)
                print(f"  ✓ ID '{element_id}' 클릭 성공 (JS 클릭)")
                return True
        except Exception as e:
            print(f"  ✗ ID '{element_id}' 클릭 실패: {e}")
            return False

    def wait_for_loading(self, timeout=10):
        """로딩 완료 대기 (processbar 사라질 때까지)"""
        try:
            self.wait.until(
                EC.invisibility_of_element_located((By.ID, "___processbar2"))
            )
            print("  ✓ 로딩 완료")
            return True
        except:
            print("  ⚠ 로딩바 감지 안됨 (페이지 로드됨)")
            return True

    def run_test(self, address="서울특별시 강남구 테헤란로 212"):
        """테스트 실행"""
        try:
            print(f"\n{'='*60}")
            print(f"간단한 IROS 테스트 시작: {self.timestamp}")
            print(f"{'='*60}\n")

            # STEP 1: 메인 페이지 접속
            print("[1단계] 메인 페이지 접속")
            self.driver.get("https://www.iros.go.kr/index.jsp")
            time.sleep(5)  # 페이지 로드 대기
            self.save_screenshot("step1_main_page")

            # STEP 2: '열람·발급' 드롭다운 메뉴 열기
            print("\n[2단계] '열람·발급' 드롭다운 메뉴 열기")

            # 드롭다운 메뉴 열기
            if self.click_element_by_text("열람", "span"):
                time.sleep(2)
                self.save_screenshot("step2_dropdown_opened")
            else:
                print("  ✗ 드롭다운 열기 실패")
                self.save_screenshot("step2_dropdown_failed")
                return False

            # STEP 3: 드롭다운 내부의 "부동산 > 열람·발급" 클릭
            print("\n[3단계] '부동산 > 열람·발급' 클릭")

            # 드롭다운 메뉴가 열린 상태에서 "부동산" 섹션의 "열람·발급" 찾기
            try:
                # XPath로 부동산 섹션 내의 "열람·발급" 링크 찾기
                link = self.wait.until(
                    EC.element_to_be_clickable((By.XPATH, "//a[contains(text(), '열람·발급')]"))
                )
                link.click()
                print("  ✓ '부동산 > 열람·발급' 클릭 성공")
                time.sleep(3)
                self.save_screenshot("step3_menu_item_clicked")
            except Exception as e:
                print(f"  ✗ 메뉴 항목 클릭 실패: {e}")
                self.save_screenshot("step3_menu_item_failed")
                return False

            # 로딩 대기
            self.wait_for_loading()
            time.sleep(2)

            # STEP 4: 페이지 전환 확인
            print("\n[4단계] 페이지 전환 확인")
            current_url = self.driver.current_url
            print(f"  현재 URL: {current_url}")

            # '처리 중입니다' 팝업 체크
            try:
                popup = self.driver.find_element(By.XPATH, "//*[contains(text(), '처리 중')]")
                print("  ✓ 로딩 팝업 감지! (페이지 전환 중)")
                time.sleep(5)
                self.save_screenshot("step4_loading_popup")
            except:
                print("  ⚠ 로딩 팝업 없음")

            self.save_screenshot("step4_current_state")

            # STEP 5: 주소 입력 시도
            print("\n[5단계] 주소 입력 시도")
            self.wait_for_loading()

            try:
                # 주소 입력창 찾기 (placeholder로 검색)
                addr_input = self.wait.until(
                    EC.presence_of_element_located(
                        (By.XPATH, "//input[@placeholder='지번 또는 도로명 주소 입력']")
                    )
                )

                # 입력창이 보이고 활성화될 때까지 대기
                self.wait.until(EC.element_to_be_clickable(
                    (By.XPATH, "//input[@placeholder='지번 또는 도로명 주소 입력']")
                ))

                addr_input.click()
                time.sleep(1)
                addr_input.clear()
                addr_input.send_keys(address)
                print(f"  ✓ 주소 입력 완료: {address}")
                time.sleep(2)
                self.save_screenshot("step5_address_entered")

                # 검색 버튼 클릭
                if self.click_element_by_text("검색", "button"):
                    time.sleep(5)
                    self.save_screenshot("step6_search_result")
                    print("  ✓ 검색 완료!")

            except Exception as e:
                print(f"  ✗ 주소 입력 단계 실패: {e}")
                self.save_screenshot("step5_address_input_failed")

            print(f"\n{'='*60}")
            print(f"테스트 완료! 결과는 {self.session_dir}에서 확인하세요.")
            print(f"{'='*60}\n")

        except Exception as e:
            print(f"\n!!! 오류 발생: {e}")
            self.save_screenshot("error_state")

        finally:
            # 브라우저 닫기 (디버깅 시 주석 처리 가능)
            time.sleep(2)
            self.driver.quit()

if __name__ == "__main__":
    # headless=False로 실행하면 브라우저 창이 보임
    bot = SimpleIrosBot(headless=True)
    bot.run_test("서울특별시 강남구 테헤란로 212")
