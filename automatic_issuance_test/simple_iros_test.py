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
        """간단한 Selenium 봇 - 최소한의 설정"""
        # 디버그 디렉토리 생성
        self.timestamp = time.strftime('%Y%m%d_%H%M%S')
        self.session_dir = f"debug_outputs/simple_run_{self.timestamp}"
        os.makedirs(self.session_dir, exist_ok=True)

        # 현재 실행 중인 코드 파일 저장
        current_file = __file__
        code_backup_path = os.path.join(self.session_dir, "code_snapshot.py")
        shutil.copy(current_file, code_backup_path)
        print(f"  ✓ 코드 스냅샷 저장: {code_backup_path}")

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

                # STEP 6: Enter 키로 검색 실행
                print("\n[6단계] Enter 키로 검색 실행")
                addr_input.send_keys(Keys.RETURN)
                print("  ✓ Enter 키 전송 완료")
                time.sleep(5)
                self.save_screenshot("step6_search_result")

                # 검색 결과 확인
                try:
                    result_text = self.driver.find_element(By.XPATH, "//*[contains(text(), '검색 결과')]")
                    print("  ✓ 검색 결과 페이지 확인")
                except:
                    print("  ⚠ 검색 결과 확인 불가")

                # STEP 7: 페이지 스크롤 및 테이블 확인
                print("\n[7단계] 검색 결과 테이블 확인")

                # 페이지 중간으로 스크롤
                self.driver.execute_script("window.scrollTo(0, 800);")
                time.sleep(2)
                self.save_screenshot("step7_scrolled_down")

                # 테이블 행 찾기
                try:
                    # 체크박스나 라디오 버튼 찾기
                    checkboxes = self.driver.find_elements(By.XPATH, "//input[@type='checkbox' or @type='radio']")
                    print(f"  ✓ 체크박스/라디오 버튼 {len(checkboxes)}개 발견")

                    # 테이블 행 찾기
                    table_rows = self.driver.find_elements(By.XPATH, "//tr[contains(@class, 'gRow')]")
                    if not table_rows:
                        table_rows = self.driver.find_elements(By.XPATH, "//tbody/tr")
                    print(f"  ✓ 테이블 행 {len(table_rows)}개 발견")

                except Exception as e:
                    print(f"  ⚠ 테이블 분석 중 오류: {e}")

                # STEP 8: 첫 번째 부동산 선택 (체크박스)
                print("\n[8단계] 첫 번째 부동산 선택 (체크박스 클릭)")
                selected = False

                # 체크박스 찾기 및 정보 출력
                try:
                    checkboxes = self.driver.find_elements(By.XPATH, "//input[@type='checkbox']")
                    print(f"  [로그] 전체 체크박스 개수: {len(checkboxes)}")

                    # 테이블 내의 체크박스만 필터링
                    table_checkboxes = self.driver.find_elements(By.XPATH,
                        "//table//tbody//input[@type='checkbox']")
                    print(f"  [로그] 테이블 내 체크박스 개수: {len(table_checkboxes)}")

                    if len(table_checkboxes) > 0:
                        # 첫 번째 체크박스 정보 출력
                        first_checkbox = table_checkboxes[0]
                        checkbox_id = first_checkbox.get_attribute('id')
                        is_checked = first_checkbox.is_selected()
                        is_displayed = first_checkbox.is_displayed()
                        is_enabled = first_checkbox.is_enabled()

                        print(f"  [로그] 첫 번째 체크박스 ID: {checkbox_id}")
                        print(f"  [로그] 선택 여부: {is_checked}")
                        print(f"  [로그] 화면 표시 여부: {is_displayed}")
                        print(f"  [로그] 활성화 여부: {is_enabled}")

                        # 클릭 시도
                        try:
                            # 방법 1: 일반 클릭
                            first_checkbox.click()
                            print("  ✓ 체크박스 클릭 성공 (일반 클릭)")
                            selected = True
                        except:
                            # 방법 2: JavaScript 클릭
                            try:
                                self.driver.execute_script("arguments[0].click();", first_checkbox)
                                print("  ✓ 체크박스 클릭 성공 (JavaScript)")
                                selected = True
                            except Exception as e:
                                print(f"  ✗ 체크박스 클릭 실패: {e}")

                        time.sleep(2)

                        # 선택 후 상태 확인
                        is_checked_after = first_checkbox.is_selected()
                        print(f"  [로그] 클릭 후 선택 여부: {is_checked_after}")
                        self.save_screenshot("step8_checkbox_clicked")

                        if not is_checked_after:
                            print("  ⚠ 경고: 체크박스가 선택되지 않았습니다")

                    else:
                        print("  ✗ 테이블 내 체크박스를 찾을 수 없음")
                        # 행 클릭 시도
                        try:
                            first_row = self.driver.find_element(By.XPATH, "//tbody/tr[1]")
                            first_row.click()
                            print("  ✓ 첫 번째 행 클릭 (대안)")
                            selected = True
                            time.sleep(2)
                            self.save_screenshot("step8_row_selected")
                        except Exception as e:
                            print(f"  ✗ 행 클릭도 실패: {e}")

                except Exception as e:
                    print(f"  ✗ 8단계 오류: {e}")
                    self.save_screenshot("step8_error")

                if not selected:
                    print("  ⚠ 부동산 선택 실패")
                    self.save_screenshot("step8_selection_failed")

                # STEP 9: "다음" 버튼 클릭
                print("\n[9단계] '다음' 버튼 클릭")

                try:
                    # 하단으로 스크롤하여 "다음" 버튼이 보이도록
                    self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                    time.sleep(2)

                    # "다음" 버튼 찾기 (a 태그)
                    next_btn = self.wait.until(
                        EC.element_to_be_clickable((By.ID, "mf_wfm_potal_main_wfm_content_btn_next"))
                    )

                    # 클릭
                    next_btn.click()
                    print("  ✓ '다음' 버튼 클릭 성공 (ID)")
                    time.sleep(5)
                    self.save_screenshot("step9_after_next_click")
                    print("  ✓ 다음 페이지로 이동 완료 (부동산 소재지번 선택)")

                    # Step 9-1: 부동산 선택 페이지에서 체크박스 확인 및 선택
                    print("\n[9-1단계] 부동산 선택 확인 (부동산 소재지번 선택 페이지)")

                    try:
                        # 이 페이지의 체크박스 찾기
                        checkboxes = self.driver.find_elements(By.XPATH,
                            "//table//tbody//input[@type='checkbox']")
                        print(f"  [로그] 선택 페이지 체크박스 개수: {len(checkboxes)}")

                        if len(checkboxes) > 0:
                            first_checkbox = checkboxes[0]
                            is_checked = first_checkbox.is_selected()
                            print(f"  [로그] 체크박스 선택 여부: {is_checked}")

                            if not is_checked:
                                print("  [로그] 체크박스가 선택되지 않음 - 클릭 시도")
                                try:
                                    first_checkbox.click()
                                    print("  ✓ 체크박스 선택 완료 (일반 클릭)")
                                except:
                                    self.driver.execute_script("arguments[0].click();", first_checkbox)
                                    print("  ✓ 체크박스 선택 완료 (JavaScript)")

                                time.sleep(2)
                                is_checked_after = first_checkbox.is_selected()
                                print(f"  [로그] 클릭 후 선택 여부: {is_checked_after}")
                                self.save_screenshot("step9_1_checkbox_selected")
                            else:
                                print("  ✓ 체크박스가 이미 선택되어 있음")
                        else:
                            print("  [로그] 체크박스를 찾을 수 없음 (이미 선택되었을 수 있음)")
                    except Exception as e:
                        print(f"  ⚠ 체크박스 확인 중 오류: {e}")

                except Exception as e:
                    print(f"  ✗ '다음' 버튼 클릭 실패: {e}")
                    self.save_screenshot("step9_next_button_failed")

                # STEP 10: 두 번째 "다음" 버튼 클릭 (발급 옵션으로)
                print("\n[10단계] 발급 옵션 페이지로 이동")

                try:
                    # 페이지 하단으로 스크롤
                    self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                    time.sleep(2)

                    # 여러 방법으로 "다음" 버튼 찾기
                    # 방법 1: 클래스명으로 찾기 (btn solid medium)
                    try:
                        next_buttons = self.driver.find_elements(By.XPATH,
                            "//a[contains(@class, 'btn') and contains(@class, 'solid') and contains(text(), '다음')]")
                        if len(next_buttons) > 0:
                            # 마지막 "다음" 버튼 클릭 (하단의 버튼)
                            next_buttons[-1].click()
                            print("  ✓ '다음' 버튼 클릭 성공 (클래스명)")
                            time.sleep(5)
                            self.save_screenshot("step10_issue_options")
                            print("  ✓ 발급 옵션 페이지로 이동 완료")
                    except Exception as e:
                        print(f"  ✗ 방법 1 실패: {e}")

                        # 방법 2: JavaScript로 모든 "다음" 링크 찾아서 마지막 것 클릭
                        try:
                            script = """
                            var links = document.querySelectorAll('a');
                            var nextLinks = Array.from(links).filter(link => link.textContent.trim() === '다음');
                            if (nextLinks.length > 0) {
                                nextLinks[nextLinks.length - 1].click();
                                return true;
                            }
                            return false;
                            """
                            result = self.driver.execute_script(script)
                            if result:
                                print("  ✓ '다음' 버튼 클릭 성공 (JavaScript)")
                                time.sleep(5)
                                self.save_screenshot("step10_issue_options")
                                print("  ✓ 발급 옵션 페이지로 이동 완료")
                            else:
                                raise Exception("다음 버튼을 찾을 수 없음")
                        except Exception as e2:
                            print(f"  ✗ 방법 2 실패: {e2}")
                            self.save_screenshot("step10_next_button_failed")

                except Exception as e:
                    print(f"  ✗ 10단계 전체 실패: {e}")
                    self.save_screenshot("step10_failed")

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
