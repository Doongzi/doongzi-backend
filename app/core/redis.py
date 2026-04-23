from collections.abc import AsyncGenerator

from redis import ConnectionPool as SyncConnectionPool, Redis as SyncRedis
from redis.asyncio import ConnectionPool, Redis

from app.core.config import get_settings

settings = get_settings()

# 전역 커넥션 풀 생성 (애플리케이션 수명 주기 동안 재사용)
# decode_responses=True를 설정하여 바이트(bytes) 대신 문자열(str)로 데이터를 주고받습니다.
cache_async_pool = ConnectionPool.from_url(
    settings.redis_cache_url, decode_responses=True
)
cache_sync_pool = SyncConnectionPool.from_url(
    settings.redis_cache_url, decode_responses=True
)


async def get_cache_redis() -> AsyncGenerator[Redis, None]:
    """
    Input:
        없음
    Output:
        Redis: 비동기 레디스 클라이언트 인스턴스
    Exception:
        ConnectionError: 레디스 서버에 연결할 수 없을 때 발생
    Description:
        - FastAPI 라우터에서 Depends()를 통해 의존성 주입으로 사용하는 비동기 레디스 클라이언트를 반환합니다.
        - 커넥션 풀을 사용하여 연결을 효율적으로 재사용하며, yield 이후 aclose()를 통해 자원을 안전하게 반납합니다.
    """
    client = Redis(connection_pool=cache_async_pool)
    try:
        yield client
    finally:
        # redis-py 5.0+ 최신 버전에 맞춘 비동기 연결 종료 방식
        await client.aclose()


def get_cache_sync_client() -> SyncRedis:
    """
    Input:
        없음
    Output:
        SyncRedis: 동기 레디스 클라이언트 인스턴스
    Exception:
        ConnectionError: 레디스 서버에 연결할 수 없을 때 발생
    Description:
        - Celery 워커 내부(on_failure 등)와 같이 동기적으로 실행되는 환경에서 레디스에 접근할 때 사용하는 클라이언트를 반환합니다.
    """
    return SyncRedis(connection_pool=cache_sync_pool)


# pub/sub 전용 커넥션 풀 (DB 3) — 캐시(DB 2)와 풀 분리로 알림 채널 리소스 보장
pubsub_async_pool = ConnectionPool.from_url(
    settings.redis_pubsub_url, decode_responses=True
)
pubsub_sync_pool = SyncConnectionPool.from_url(
    settings.redis_pubsub_url, decode_responses=True
)


async def get_pubsub_redis() -> AsyncGenerator[Redis, None]:
    """
    Input:
        없음
    Output:
        Redis: pub/sub 전용 비동기 레디스 클라이언트 인스턴스
    Exception:
        ConnectionError: 레디스 서버에 연결할 수 없을 때 발생
    Description:
        - SSE 알림 엔드포인트에서 Depends()를 통해 주입받는 pub/sub 전용 비동기 클라이언트를 반환합니다.
        - DB 3번을 사용하며 캐시(DB 2)와 커넥션 풀이 분리되어 있습니다.
    """
    client = Redis(connection_pool=pubsub_async_pool)
    try:
        yield client
    finally:
        await client.aclose()


def get_pubsub_sync_client() -> SyncRedis:
    """
    Input:
        없음
    Output:
        SyncRedis: pub/sub 전용 동기 레디스 클라이언트 인스턴스
    Exception:
        ConnectionError: 레디스 서버에 연결할 수 없을 때 발생
    Description:
        - Celery 워커에서 알림 생성 완료 후 Redis publish 시 사용하는 동기 클라이언트를 반환합니다.
        - DB 3번 pub/sub 전용 풀에서 클라이언트를 가져옵니다.
    """
    return SyncRedis(connection_pool=pubsub_sync_pool)
