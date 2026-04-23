"""Price 모듈 상수 정의.

시세 조회 로직에서 사용하는 공통 상수를 정의한다.
이 모듈은 다른 price 모듈에 의존하지 않는 독립 모듈이다.
"""

from __future__ import annotations

# ────────────────────────────────────────────────────────────────
# 재시도 설정
# ────────────────────────────────────────────────────────────────

MAX_RETRIES: int = 3
"""최대 재시도 횟수. 네트워크 오류 또는 5xx 에러 시 재시도한다."""

RETRY_BACKOFF_BASE: float = 0.5
"""재시도 대기 시간 기준값 (초). Exponential backoff 적용."""

# ────────────────────────────────────────────────────────────────
# 소스별 타임아웃 설정 (초)
# ────────────────────────────────────────────────────────────────

SOURCE_TIMEOUT: dict[str, float] = {
    # 공인 시세 API
    "rtech": 10.0,
    "realtyprice": 15.0,
    # 공공 데이터 API
    "hometax": 15.0,
    "presale": 10.0,
    "real_transaction": 10.0,
    # 참고 시세 (크롤링 기반)
    "safe_jeonse": 15.0,
}
"""
소스별 HTTP 요청 타임아웃 (초).

키는 PriceSource.value 문자열과 일치한다.
BaseClient.timeout 프로퍼티에서 사용:
    timeout = SOURCE_TIMEOUT.get(self.source.value, DEFAULT_TIMEOUT)
"""

DEFAULT_TIMEOUT: float = 5.0
"""SOURCE_TIMEOUT에 없는 소스의 기본 타임아웃 (초)."""

# ────────────────────────────────────────────────────────────────
# Juso API 설정
# ────────────────────────────────────────────────────────────────

JUSO_API_TIMEOUT: float = 10.0
"""행정안전부 주소 API(Juso API) 타임아웃 (초)."""

# ────────────────────────────────────────────────────────────────
# 가격 범위 검증
# ────────────────────────────────────────────────────────────────

MIN_VALID_PRICE: int = 10_000_000
"""유효한 최소 시세 (원). 1천만원 미만은 이상치로 간주."""

MAX_VALID_PRICE: int = 100_000_000_000
"""유효한 최대 시세 (원). 1000억원 초과는 이상치로 간주."""

# ────────────────────────────────────────────────────────────────
# 면적 매칭 허용 오차
# ────────────────────────────────────────────────────────────────

AREA_TOLERANCE: float = 3.0
"""전용면적 매칭 허용 오차 (㎡). 실거래가 매칭 등에 사용."""

# ────────────────────────────────────────────────────────────────
# 실거래가 조회 기간
# ────────────────────────────────────────────────────────────────

REAL_TRANSACTION_MONTHS: int = 12
"""실거래가 조회 기간 (개월). HUG 가이드라인 기준 1년."""

# ────────────────────────────────────────────────────────────────
# R-Tech API 설정
# ────────────────────────────────────────────────────────────────

RTECH_BASE_URL: str = "https://www.rtech.or.kr"
"""부동산테크(R-Tech) API 기본 URL."""

RTECH_DEFAULT_HEADERS: dict[str, str] = {
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://www.rtech.or.kr/land/landMap.do",
}
"""R-Tech API 호출 시 사용하는 기본 HTTP 헤더."""

# R-Tech 시세 조회 파라미터 상수
RTECH_TRADE_TYPE_PRICE: str = "1"
"""시세 조회 타입. 1=시세, 2=실거래, 3=매물, 4=분양, 5=입주."""

RTECH_TRADE_CODE_SALE: str = "1"
"""매매 거래 코드."""

RTECH_TRADE_CODE_JEONSE: str = "2"
"""전세 거래 코드."""

RTECH_AREA_CODE_ALL: str = "0"
"""전체 면적 코드."""

RTECH_AREA_FLAG_DEFAULT: str = "10000000"
"""면적 플래그 기본값."""

RTECH_CATEGORY_APARTMENT: str = "1"
"""카테고리 코드: 아파트."""

RTECH_CATEGORY_OFFICETEL: str = "4"
"""카테고리 코드: 오피스텔."""
