from collections.abc import AsyncGenerator

from redis import ConnectionPool as SyncConnectionPool, Redis as SyncRedis
from redis.asyncio import ConnectionPool, Redis

from app.core.config import get_settings

settings = get_settings()

# 전역 커넥션 풀 생성 (애플리케이션 수명 주기 동안 재사용)
# decode_responses=True를 설정하여 바이트(bytes) 대신 문자열(str)로 데이터를 주고받습니다.
async_pool = ConnectionPool.from_url(settings.redis_cache_url, decode_responses=True)
sync_pool = SyncConnectionPool.from_url(settings.redis_cache_url, decode_responses=True)


async def get_redis() -> AsyncGenerator[Redis, None]:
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
    client = Redis(connection_pool=async_pool)
    try:
        yield client
    finally:
        # redis-py 5.0+ 최신 버전에 맞춘 비동기 연결 종료 방식
        await client.aclose()


def get_redis_sync_client() -> SyncRedis:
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
    return SyncRedis(connection_pool=sync_pool)
