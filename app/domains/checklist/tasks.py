import asyncio
import logging
from datetime import datetime, timedelta, timezone

from redis import Redis as SyncRedis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.celery_app import celery_app
from app.core.config import get_settings
from app.core.redis import get_cache_sync_client
from app.domains.checklist.services.issuance_service import _is_stale_pending_task
from app.models.enums import IssuanceErrorCodeEnum, TaskStatusEnum
from app.models.issuance import IssuanceTask

logger = logging.getLogger("checklist.tasks")

PROCESSING_TASK_TIMEOUT = timedelta(minutes=20)


def _classify_stale_task(
    task: IssuanceTask,
    now: datetime,
    redis_client: SyncRedis,
) -> IssuanceErrorCodeEnum | None:
    """
    Input:
        - task (IssuanceTask): 분류할 발급 작업 레코드
        - now (datetime): 현재 UTC 기준 시각
        - redis_client (SyncRedis): 워커 heartbeat 키 조회용 동기 Redis 클라이언트

    Output:
        - IssuanceErrorCodeEnum.STALE_PENDING: PENDING 상태가 5분을 초과한 경우
        - IssuanceErrorCodeEnum.WORKER_DEAD: 워커 heartbeat TTL이 만료된 경우
        - IssuanceErrorCodeEnum.STALE_PROCESSING: PROCESSING 상태가 20분을 초과한 경우
        - None: 정상 진행 중

    Exception:
        - 없음

    Description:
        - PENDING 태스크는 시간 기준으로만 판정합니다.
        - PROCESSING 태스크는 워커 생존 여부를 먼저 확인합니다.
          worker_id가 있고 Redis 키가 없으면(TTL 만료) WORKER_DEAD를 반환합니다.
          워커가 살아있어도 updated_at 기준 20분을 초과하면 STALE_PROCESSING을 반환합니다.
        - worker_id가 없는 구버전 태스크는 시간 기준만 적용합니다.
    """
    if _is_stale_pending_task(task, now):
        return IssuanceErrorCodeEnum.STALE_PENDING

    if task.status != TaskStatusEnum.PROCESSING:
        return None

    if task.worker_id and not redis_client.exists(f"worker:{task.worker_id}"):
        return IssuanceErrorCodeEnum.WORKER_DEAD

    updated_at = task.updated_at
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    if now - updated_at >= PROCESSING_TASK_TIMEOUT:
        return IssuanceErrorCodeEnum.STALE_PROCESSING

    return None


@celery_app.task(name="beat.cleanup_stale_tasks")
def cleanup_stale_tasks() -> dict:
    """
    Input:
        없음

    Output:
        dict: 정리된 태스크 ID 목록 {"cleaned": [str, ...]}

    Exception:
        - 없음 (내부 예외는 로깅 후 빈 결과 반환)

    Description:
        - PENDING/PROCESSING 상태로 고착된 IssuanceTask를 FAILED로 자동 정리합니다.
        - PENDING 5분 초과 → STALE_PENDING
        - 워커 heartbeat TTL 만료 → WORKER_DEAD
        - PROCESSING 20분 초과 → STALE_PROCESSING
        - backend는 비동기 SQLAlchemy를 사용하므로 asyncio.run()으로 비동기 함수를 호출합니다.
    """
    redis_client = get_cache_sync_client()
    # NullPool: prefork worker에서 asyncio.run()을 호출할 때마다 새 이벤트 루프가 생성되므로
    # 커넥션 풀을 재사용하면 "Future attached to a different loop" 에러 발생.
    # NullPool은 커넥션을 풀링하지 않아 루프 경계 문제를 원천 차단함.
    settings = get_settings()
    engine = create_async_engine(str(settings.database_url), poolclass=NullPool)
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    try:
        return asyncio.run(_cleanup_stale_tasks_async(redis_client, session_factory))
    finally:
        asyncio.run(engine.dispose())


async def _cleanup_stale_tasks_async(
    redis_client: SyncRedis, session_factory: async_sessionmaker
) -> dict:
    """
    Input:
        - redis_client (SyncRedis): 워커 heartbeat 키 조회용 동기 Redis 클라이언트
        - session_factory (async_sessionmaker): NullPool 엔진 기반 세션 팩토리

    Output:
        dict: 정리된 태스크 ID 목록 {"cleaned": [str, ...]}

    Exception:
        - 없음 (예외 발생 시 로깅 후 빈 결과 반환)

    Description:
        - DB에서 PENDING/PROCESSING 상태의 IssuanceTask를 조회합니다.
        - _classify_stale_task로 원인을 판정하고 해당 에러코드와 함께 FAILED로 변경합니다.
        - 모든 변경을 단일 트랜잭션으로 커밋합니다.
    """
    now = datetime.now(timezone.utc)
    stale_ids: list[str] = []

    try:
        async with session_factory() as session:
            result = await session.execute(
                select(IssuanceTask).where(
                    IssuanceTask.status.in_(
                        [TaskStatusEnum.PENDING, TaskStatusEnum.PROCESSING]
                    )
                )
            )
            candidates = result.scalars().all()

            for task in candidates:
                error_code = _classify_stale_task(task, now, redis_client)
                if error_code is not None:
                    task.status = TaskStatusEnum.FAILED
                    task.error_code = error_code
                    stale_ids.append(str(task.id))
                    logger.warning(
                        "Stale task cleaned up: task_id=%s, error_code=%s, worker_id=%s",
                        task.id,
                        error_code,
                        task.worker_id,
                    )

            await session.commit()
    except Exception:
        logger.exception("cleanup_stale_tasks failed")

    return {"cleaned": stale_ids}
