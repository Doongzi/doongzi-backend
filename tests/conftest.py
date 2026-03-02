"""공통 pytest fixture."""

from __future__ import annotations

from typing import AsyncGenerator

import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from redis.asyncio import Redis, ConnectionPool

from app.main import app
from app.core.config import get_settings
from app.core.redis import get_redis

settings = get_settings()


def pytest_configure(config):
    """커스텀 마커 등록."""
    config.addinivalue_line(
        "markers", "integration: 실제 외부 API 호출 (네트워크 필요)"
    )


@pytest_asyncio.fixture
async def redis() -> AsyncGenerator[Redis, None]:
    """
    Description:
        - 테스트마다 독립적인 ConnectionPool을 생성하여 이벤트 루프 충돌을 방지합니다.
        - settings.redis_cache_url 속성을 사용하여 독립적인 ConnectionPool을 생성합니다.
    """
    test_pool = ConnectionPool.from_url(settings.redis_cache_url, decode_responses=True)
    client = Redis(connection_pool=test_pool)

    try:
        yield client
    finally:
        await client.flushdb()
        await client.aclose()
        await test_pool.disconnect()


@pytest_asyncio.fixture
async def client(redis: Redis) -> AsyncGenerator[AsyncClient, None]:
    """
    Description:
        - FastAPI의 dependency_overrides를 사용하여 앱 내부의 Redis 클라이언트를
          테스트용 클라이언트로 교체합니다.
    """
    # 앱 내부에서 사용하는 Redis 의존성을 테스트용 피스처로 대체
    app.dependency_overrides[get_redis] = lambda: redis

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    # 테스트 종료 후 오버라이드 제거
    app.dependency_overrides.clear()
