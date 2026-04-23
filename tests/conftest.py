"""공통 pytest fixture."""

from __future__ import annotations

from typing import AsyncGenerator

import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from redis.asyncio import Redis, ConnectionPool
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.main import app
from app.core.config import get_settings
from app.core.redis import get_cache_redis
from app.db.session import get_db

settings = get_settings()


def pytest_configure(config):
    """커스텀 마커 등록."""
    config.addinivalue_line(
        "markers", "integration: 실제 외부 API 호출 (네트워크 필요)"
    )


@pytest_asyncio.fixture
async def db_session():
    """
    Input:
        없음

    Output:
        AsyncSession: 실제 DB에 연결되지만 테스트 종료 시 항상 롤백되는 안전한 세션

    Exception:
        없음

    Description:
        - 매 테스트마다 NullPool 기반의 새 엔진을 생성하여 이벤트 루프 충돌을 방지합니다.
        - join_transaction_mode="create_savepoint"를 통해 앱 내부의 commit()을 Savepoint로
          전환하여 테스트 종료 시 전체 트랜잭션을 롤백, 데이터 오염 없이 실제 DB를 검증합니다.
    """

    # 1. 매 테스트마다 해당 루프에 종속되는 새로운 엔진 생성 (NullPool 필수)
    engine = create_async_engine(
        str(settings.database_url), echo=False, poolclass=NullPool
    )

    async with engine.connect() as connection:
        transaction = await connection.begin()

        # 2. join_transaction_mode="create_savepoint"를 통해
        # 앱 내부나 테스트 코드에서 호출되는 commit()을 진짜 commit이 아닌 Savepoint로 전환!
        session = AsyncSession(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )

        yield session

        # 3. 테스트 종료 후 안전하게 롤백 및 세션 종료
        await session.close()
        await transaction.rollback()

    # 4. 엔진 찌꺼기 폐기
    await engine.dispose()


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
    app.dependency_overrides[get_cache_redis] = lambda: redis

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    # 테스트 종료 후 오버라이드 제거
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def client_with_db(redis, db_session):
    """
    Input:
        redis (Redis): 테스트 격리용 Redis 클라이언트
        db_session (AsyncSession): 롤백 보장 DB 세션

    Output:
        AsyncClient: get_db, get_redis가 실제 인프라로 교체된 통합 테스트용 HTTP 클라이언트

    Exception:
        없음

    Description:
        - get_db, get_cache_redis 의존성을 실제 DB/Redis로 교체하여 모킹 없는 엔드투엔드 테스트를 지원합니다.
        - DB 세션은 db_session 픽스처가 관리하므로 테스트 종료 시 자동 롤백됩니다.
    """
    # get_db 의존성을 Rollback 되는 테스트 세션으로 교체!
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_cache_redis] = lambda: redis

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()
