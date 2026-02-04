import os
import time
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver import ActionChains

class IrosBot:
    def __init__(self):
        self.timestamp = time.strftime('%Y%m%d_%H%M%S')
        self.session_dir = f"debug_outputs/run_{self.timestamp}"
        os.makedirs(self.session_dir, exist_ok=True)

        options = uc.ChromeOptions()
        options.add_argument('--window-size=1920,1080')
        options.add_argument('--no-sandbox')
        options.add_argument('--disable-dev-shm-usage')
        
        self.driver = uc.Chrome(options=options, version_main=144)

    def save_debug_log(self, step_name):
        base_path = os.path.join(self.session_dir, step_name)
        self.driver.save_screenshot(f"{base_path}.png")
        with open(f"{base_path}.html", "w", encoding="utf-8") as f:
            f.write(self.driver.page_source)
        print(f"  [LOG] {step_name} 저장 완료")

    def force_click(self, element):
        """요소 객체를 직접 받아서 JS로 클릭"""
        self.driver.execute_script("arguments[0].click();", element)

    def run(self, address):
        try:
            print(f"=== 세션 시작: {self.timestamp} ===")
            self.driver.get("https://www.iros.go.kr/index.jsp")
            
            wait = WebDriverWait(self.driver, 20)
            time.sleep(10) # WebSquare 로드 대기
            self.save_debug_log("step1_main")

            # 1. '열람·발급' 메뉴에 마우스 오버 (Hover)
            main_menu = wait.until(EC.presence_of_element_located((By.ID, "mf_wfm_potal_main_wf_header_gen_depth1_0_spa_top_menu1")))
            actions = ActionChains(self.driver)
            actions.move_to_element(main_menu).perform()
            print("메뉴 호버 완료")
            time.sleep(2)

            # 2. '부동산 -> 소재지번으로 열람' 버튼 정밀 타격
            # 이 버튼은 보통 열람·발급 메뉴 하위에 동적으로 나타남
            target_sub_menu = wait.until(EC.element_to_be_clickable((By.XPATH, "//a[contains(text(), '소재지번으로 열람')]")))
            self.force_click(target_sub_menu)
            print("부동산 소재지번 메뉴 클릭 성공")

            # 3. 페이지 전환 및 로딩 대기
            time.sleep(10)
            wait.until(EC.get_page_source_contains("소재지번")) # 페이지 텍스트로 확인
            self.save_debug_log("step2_search_page")

            # 4. 주소 입력창 탐색 및 입력
            print(f"주소 입력: {address}")
            addr_input = wait.until(EC.presence_of_element_located((By.XPATH, "//input[contains(@class, 'w2input') and @type='text']")))
            self.driver.execute_script("arguments[0].value = '';", addr_input)
            addr_input.click()
            addr_input.send_keys(address)
            addr_input.send_keys(Keys.ENTER)

            # 5. 결과 대기 및 선택
            time.sleep(8)
            self.save_debug_log("step3_results")
            
            select_btns = self.driver.find_elements(By.XPATH, "//*[self::button or self::a][contains(text(), '선택')]")
            if select_btns:
                self.force_click(select_btns[0])
                print("항목 선택 완료")
                time.sleep(5)
                self.save_debug_log("step4_final")
            else:
                print("결과가 없습니다.")

        except Exception as e:
            print(f"!!! 에러: {e}")
            self.save_debug_log("error_state")
        finally:
            self.driver.quit()

if __name__ == "__main__":
    bot = IrosBot()
    bot.run("서울특별시 강남구 테헤란로 212")