"""외부 시세 조회 클라이언트의 추상 베이스 클래스.

모든 client는 이 인터페이스를 상속하며, service.py는 BaseClient 타입에만 의존한다.
Strategy Pattern의 인터페이스 역할을 한다.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod

import httpx

from app.domains.checklist.utils.price.address import ResolvedAddress
from app.domains.checklist.utils.price.constants import (
    DEFAULT_TIMEOUT,
    MAX_RETRIES,
    RETRY_BACKOFF_BASE,
    SOURCE_TIMEOUT,
)
from app.domains.checklist.utils.price.enums import PriceSource
from app.domains.checklist.utils.price.schemas import EnrichedPriceQuery, PriceResult

logger = logging.getLogger("price.client")


class BaseClient(ABC):
    """외부 시세 조회 클라이언트 추상 베이스.

    각 구현체는 source_name, base_url, is_crawling을 정의하고,
    _do_fetch에 실제 조회/파싱 로직을 구현한다.

    fetch_price()는 공통 로직(타임아웃, 재시도, 로깅, 에러 캐치)을 제공하므로
    하위 클래스는 override하지 않는다.
    """

    def __init__(self, http_client: httpx.AsyncClient) -> None:
        self.http_client = http_client

    # ────────────────────────────────────────
    # 하위 클래스 필수 구현
    # ────────────────────────────────────────

    @property
    @abstractmethod
    def source_name(self) -> str:
        """데이터 소스 식별자 (예: "rtech", "realtyprice")."""
        ...

    @property
    @abstractmethod
    def source(self) -> PriceSource:
        """PriceSource enum 값."""
        ...

    @property
    @abstractmethod
    def base_url(self) -> str:
        """외부 API 기본 URL."""
        ...

    @property
    @abstractmethod
    def is_crawling(self) -> bool:
        """크롤링 기반 여부 (모니터링 분류용)."""
        ...

    @abstractmethod
    async def _do_fetch(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """실제 시세 조회 + 파싱 로직. 하위 클래스가 구현한다.

        - 성공 시 PriceResult 반환
        - 데이터 없음 시 None 반환
        - 예외는 fetch_price()에서 잡으므로 여기서는 자유롭게 raise 가능
        """
        ...

    @abstractmethod
    async def health_check(self) -> bool:
        """데이터 소스의 가용성을 확인한다."""
        ...

    # ────────────────────────────────────────
    # 공통 로직 (하위 클래스 override 불필요)
    # ────────────────────────────────────────

    @property
    def timeout(self) -> float:
        """소스 특성에 맞는 타임아웃 (초)."""
        return SOURCE_TIMEOUT.get(self.source.value, DEFAULT_TIMEOUT)

    def _extract_address_key(self, address: ResolvedAddress) -> dict:
        """API별 주소 키를 추출한다. 필요 시 하위 클래스가 override."""
        return {"address": address.road_address}

    async def fetch_price(self, query: EnrichedPriceQuery) -> PriceResult | None:
        """시세를 조회하여 반환한다. 조회 불가 시 None.

        공통 처리:
        - 타임아웃 관리
        - 재시도 (네트워크/5xx 에러만)
        - 구조화된 로깅
        - 모든 예외를 캐치하여 None 반환 (Fallback 판단은 Service가 담당)
        """
        last_error: Exception | None = None
        last_attempt = 0

        for attempt in range(1, MAX_RETRIES + 1):
            last_attempt = attempt
            start = time.monotonic()
            try:
                result = await self._do_fetch(query)
                duration_ms = (time.monotonic() - start) * 1000
                if result is None:
                    self._log(
                        query,
                        success=False,
                        duration_ms=duration_ms,
                        attempt=attempt,
                        error="데이터 없음",
                    )
                else:
                    self._log(
                        query,
                        success=True,
                        duration_ms=duration_ms,
                        attempt=attempt,
                    )
                return result

            except httpx.TimeoutException as e:
                duration_ms = (time.monotonic() - start) * 1000
                last_error = e
                self._log(
                    query,
                    success=False,
                    duration_ms=duration_ms,
                    attempt=attempt,
                    error=f"타임아웃 ({self.timeout}s)",
                )
                if attempt < MAX_RETRIES:
                    await self._backoff(attempt)
                    continue
                break

            except httpx.HTTPStatusError as e:
                duration_ms = (time.monotonic() - start) * 1000
                status = e.response.status_code
                last_error = e
                self._log(
                    query,
                    success=False,
                    duration_ms=duration_ms,
                    attempt=attempt,
                    error=f"HTTP {status}",
                )
                # 5xx만 재시도, 4xx는 즉시 포기
                if 500 <= status < 600 and attempt < MAX_RETRIES:
                    await self._backoff(attempt)
                    continue
                break

            except Exception as e:  # noqa: BLE001 — 파싱 에러 등
                duration_ms = (time.monotonic() - start) * 1000
                last_error = e
                self._log(
                    query,
                    success=False,
                    duration_ms=duration_ms,
                    attempt=attempt,
                    error=str(e),
                )
                # 파싱 에러는 재시도 무의미
                break

        logger.warning(
            "[%s] 최종 실패 (시도 %d회): %s",
            self.source_name,
            last_attempt,
            last_error,
        )
        return None

    async def _backoff(self, attempt: int) -> None:
        """Exponential backoff."""
        import asyncio

        wait = RETRY_BACKOFF_BASE * (2 ** (attempt - 1))
        await asyncio.sleep(wait)

    def _log(
        self,
        query: EnrichedPriceQuery,
        *,
        success: bool,
        duration_ms: float,
        attempt: int,
        error: str | None = None,
    ) -> None:
        """구조화된 로그 출력."""
        level = logging.INFO if success else logging.WARNING
        logger.log(
            level,
            "client_call | source=%s crawling=%s housing=%s attempt=%d success=%s duration=%.1fms error=%s",
            self.source_name,
            self.is_crawling,
            query.housing_type.value,
            attempt,
            success,
            duration_ms,
            error,
        )
