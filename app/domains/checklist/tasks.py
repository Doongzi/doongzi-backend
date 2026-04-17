import asyncio
import logging
from datetime import datetime, timedelta, timezone

from redis import Redis as SyncRedis
from sqlalchemy import select

from app.core.celery_app import celery_app
from app.core.redis import get_cache_sync_client
from app.db.session import async_session_factory
from app.domains.checklist.services.issuance_service import _is_stale_pending_task
from app.models.enums import IssuanceErrorCodeEnum, TaskStatusEnum
from app.models.issuance import IssuanceTask

logger = logging.getLogger("checklist.tasks")

PROCESSING_TASK_TIMEOUT = timedelta(minutes=20)


def _is_stale_processing_task(
    task: IssuanceTask,
    now: datetime,
    redis_client: SyncRedis,
) -> bool:
    """
    Input:
        - task (IssuanceTask): stale 여부를 확인할 발급 작업 레코드
        - now (datetime): 현재 UTC 기준 시각
        - redis_client (SyncRedis): 워커 heartbeat 키 조회용 동기 Redis 클라이언트

    Output:
        - bool: PROCESSING 상태 작업이 stale로 판단되면 True

    Exception:
        - 없음

    Description:
        - PROCESSING 상태가 아니면 False를 반환합니다.
        - worker_id가 있으면 Redis 키 `worker:{worker_id}` 존재 여부로 워커 생존을 확인합니다.
          키가 없으면(TTL 만료) 워커 사망으로 판단해 즉시 True를 반환합니다.
        - 워커가 살아있어도 `updated_at` 기준 PROCESSING_TASK_TIMEOUT(20분) 초과 시
          태스크 hang으로 판단해 True를 반환합니다.
        - worker_id가 없는 경우(구버전 태스크 등) 시간 기준만 적용합니다.
    """
    if task.status != TaskStatusEnum.PROCESSING:
        return False

    if task.worker_id:
        worker_alive = redis_client.exists(f"worker:{task.worker_id}")
        if not worker_alive:
            return True  # 워커 사망 → 즉시 stale

    updated_at = task.updated_at
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    return now - updated_at >= PROCESSING_TASK_TIMEOUT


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
        - PENDING/PROCESSING 상태로 고착된 IssuanceTask를 FAILED(TIMEOUT)로 자동 정리합니다.
        - backend는 비동기 SQLAlchemy를 사용하므로 asyncio.run()으로 비동기 함수를 호출합니다.
        - Redis DB 2(cache)를 사용해 워커 heartbeat 키를 조회합니다.
    """
    redis_client = get_cache_sync_client()
    return asyncio.run(_cleanup_stale_tasks_async(redis_client))


async def _cleanup_stale_tasks_async(redis_client: SyncRedis) -> dict:
    """
    Input:
        - redis_client (SyncRedis): 워커 heartbeat 키 조회용 동기 Redis 클라이언트

    Output:
        dict: 정리된 태스크 ID 목록 {"cleaned": [str, ...]}

    Exception:
        - 없음 (예외 발생 시 로깅 후 빈 결과 반환)

    Description:
        - DB에서 PENDING/PROCESSING 상태의 IssuanceTask를 조회합니다.
        - 각 태스크에 대해 stale 여부를 판정하고, stale이면 FAILED(TIMEOUT)로 변경합니다.
        - 모든 변경을 단일 트랜잭션으로 커밋합니다.
    """
    now = datetime.now(timezone.utc)
    stale_ids: list[str] = []

    try:
        async with async_session_factory() as session:
            result = await session.execute(
                select(IssuanceTask).where(
                    IssuanceTask.status.in_(
                        [TaskStatusEnum.PENDING, TaskStatusEnum.PROCESSING]
                    )
                )
            )
            candidates = result.scalars().all()

            for task in candidates:
                if _is_stale_pending_task(task, now) or _is_stale_processing_task(
                    task, now, redis_client
                ):
                    task.status = TaskStatusEnum.FAILED
                    task.error_code = IssuanceErrorCodeEnum.TIMEOUT
                    stale_ids.append(str(task.id))
                    logger.warning(
                        "Stale task cleaned up: task_id=%s, status=%s, worker_id=%s",
                        task.id,
                        task.status,
                        task.worker_id,
                    )

            await session.commit()
    except Exception:
        logger.exception("cleanup_stale_tasks failed")

    return {"cleaned": stale_ids}
