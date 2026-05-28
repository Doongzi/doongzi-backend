import asyncio
import logging
from datetime import datetime, timedelta, timezone

from redis import Redis as SyncRedis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.alerting import send_discord_alert
from app.core.celery_app import celery_app
from app.core.config import get_settings
from app.core.redis import get_cache_sync_client
from app.domains.checklist.ledger_analysis.schema import get_parse_status
from app.domains.checklist.services.issuance_service import _is_stale_pending_task
from app.domains.clause.policy import (
    is_stale_pending_clause_task,
)
from app.models.analysis import File
from app.models.clause import ClauseTask
from app.models.enums import (
    ClauseErrorCodeEnum,
    DocumentTypeEnum,
    FileRoleEnum,
    IssuanceErrorCodeEnum,
    OcrErrorCodeEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.ocr import OcrTask

logger = logging.getLogger("checklist.tasks")

ISSUANCE_PROCESSING_TIMEOUT = timedelta(minutes=20)
OCR_PENDING_TIMEOUT = timedelta(minutes=5)
OCR_PROCESSING_TIMEOUT = timedelta(minutes=30)
CLAUSE_PROCESSING_TIMEOUT = timedelta(minutes=10)
LEDGER_PARSE_PENDING_TIMEOUT = timedelta(minutes=5)
LEDGER_PARSE_PROCESSING_TIMEOUT = timedelta(minutes=30)
LEDGER_PARSE_STALE_PENDING = "STALE_PENDING"
LEDGER_PARSE_STALE_PROCESSING = "STALE_PROCESSING"
LEDGER_PARSE_WORKER_DEAD = "WORKER_DEAD"


def _classify_stale_issuance_task(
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
    if now - updated_at >= ISSUANCE_PROCESSING_TIMEOUT:
        return IssuanceErrorCodeEnum.STALE_PROCESSING

    return None


def _classify_stale_ocr_task(
    task: OcrTask,
    now: datetime,
    redis_client: SyncRedis,
) -> OcrErrorCodeEnum | None:
    """
    Input:
        - task (OcrTask): 분류할 OCR 작업 레코드
        - now (datetime): 현재 UTC 기준 시각
        - redis_client (SyncRedis): 워커 heartbeat 키 조회용 동기 Redis 클라이언트

    Output:
        - OcrErrorCodeEnum.STALE_PENDING: PENDING 상태가 5분을 초과한 경우
        - OcrErrorCodeEnum.WORKER_DEAD: 워커 heartbeat TTL이 만료된 경우
        - OcrErrorCodeEnum.STALE_PROCESSING: PROCESSING 상태가 30분을 초과한 경우
        - None: 정상 진행 중

    Exception:
        - 없음

    Description:
        - PENDING 태스크는 created_at 기준 5분 초과 시 STALE_PENDING을 반환합니다.
        - PROCESSING 태스크는 워커 생존 여부를 먼저 확인합니다.
          worker_id가 있고 Redis 키가 없으면(TTL 만료) WORKER_DEAD를 반환합니다.
          워커가 살아있어도 updated_at 기준 30분을 초과하면 STALE_PROCESSING을 반환합니다.
        - worker_id가 없는 구버전 태스크는 시간 기준만 적용합니다.
    """
    if task.status == TaskStatusEnum.PENDING:
        created_at = task.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        if now - created_at >= OCR_PENDING_TIMEOUT:
            return OcrErrorCodeEnum.STALE_PENDING
        return None

    if task.status != TaskStatusEnum.PROCESSING:
        return None

    if task.worker_id and not redis_client.exists(f"worker:{task.worker_id}"):
        return OcrErrorCodeEnum.WORKER_DEAD

    updated_at = task.updated_at
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    if now - updated_at >= OCR_PROCESSING_TIMEOUT:
        return OcrErrorCodeEnum.STALE_PROCESSING

    return None


def _classify_stale_clause_task(
    task: ClauseTask,
    now: datetime,
    redis_client: SyncRedis,
) -> ClauseErrorCodeEnum | None:
    """
    Input:
        - task (ClauseTask): 분류할 독소조항 분석 작업 레코드
        - now (datetime): 현재 UTC 기준 시각
        - redis_client (SyncRedis): 워커 heartbeat 키 조회용 동기 Redis 클라이언트

    Output:
        - ClauseErrorCodeEnum.STALE_PENDING: PENDING 상태가 5분을 초과한 경우
        - ClauseErrorCodeEnum.WORKER_DEAD: 워커 heartbeat TTL이 만료된 경우
        - ClauseErrorCodeEnum.STALE_PROCESSING: PROCESSING 상태가 10분을 초과한 경우
        - None: 정상 진행 중

    Exception:
        - 없음

    Description:
        - PENDING은 created_at 기준 5분, PROCESSING은 updated_at 기준 10분으로 판정합니다.
        - PROCESSING 태스크는 worker_id가 있으면 heartbeat 생존 여부를 먼저 확인합니다.
    """
    if task.status == TaskStatusEnum.PENDING:
        if is_stale_pending_clause_task(task.status, task.created_at, now):
            return ClauseErrorCodeEnum.STALE_PENDING
        return None

    if task.status != TaskStatusEnum.PROCESSING:
        return None

    if task.worker_id and not redis_client.exists(f"worker:{task.worker_id}"):
        return ClauseErrorCodeEnum.WORKER_DEAD

    updated_at = task.updated_at
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=timezone.utc)
    if now - updated_at >= CLAUSE_PROCESSING_TIMEOUT:
        return ClauseErrorCodeEnum.STALE_PROCESSING

    return None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _parse_iso_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _as_utc(parsed)


def _ledger_parse_marker_updated_at(file: File) -> datetime:
    payload = file.ocr_text if isinstance(file.ocr_text, dict) else {}
    parse_quality = payload.get("parse_quality")
    marker_updated_at = None
    if isinstance(parse_quality, dict):
        marker_updated_at = _parse_iso_datetime(parse_quality.get("updated_at"))
    fallback = file.updated_at or file.created_at or datetime.now(timezone.utc)
    return marker_updated_at or _as_utc(fallback)


def _ledger_parse_worker_id(file: File) -> str | None:
    payload = file.ocr_text if isinstance(file.ocr_text, dict) else {}
    parse_quality = payload.get("parse_quality")
    if not isinstance(parse_quality, dict):
        return None
    worker_id = parse_quality.get("worker_id")
    return worker_id if isinstance(worker_id, str) and worker_id.strip() else None


def _classify_stale_ledger_parse(
    file: File,
    now: datetime,
    redis_client: SyncRedis,
) -> str | None:
    parse_status = get_parse_status(file.ocr_text)
    marker_updated_at = _ledger_parse_marker_updated_at(file)

    if parse_status == "PENDING":
        if now - marker_updated_at >= LEDGER_PARSE_PENDING_TIMEOUT:
            return LEDGER_PARSE_STALE_PENDING
        return None

    if parse_status != "PROCESSING":
        return None

    worker_id = _ledger_parse_worker_id(file)
    if worker_id and not redis_client.exists(f"worker:{worker_id}"):
        return LEDGER_PARSE_WORKER_DEAD

    if now - marker_updated_at >= LEDGER_PARSE_PROCESSING_TIMEOUT:
        return LEDGER_PARSE_STALE_PROCESSING

    return None


def _mark_ledger_parse_failed(file: File, error_code: str) -> None:
    payload = dict(file.ocr_text) if isinstance(file.ocr_text, dict) else {}
    parse_quality = payload.get("parse_quality")
    parse_quality = dict(parse_quality) if isinstance(parse_quality, dict) else {}
    warnings = parse_quality.get("warnings")
    warnings = list(warnings) if isinstance(warnings, list) else []
    if error_code not in warnings:
        warnings.append(error_code)

    parse_quality.update(
        {
            "status": "FAILED",
            "warnings": warnings,
            "error_code": error_code,
            "updated_at": _utc_now_iso(),
        }
    )
    payload["parse_quality"] = parse_quality
    file.ocr_text = payload


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@celery_app.task(name="beat.cleanup_stale_tasks")
def cleanup_stale_tasks() -> dict:
    """
    Input:
        없음

    Output:
        dict: 정리된 태스크 ID 목록 {"issuance": [...], "ocr": [...], "clause": [...], "ledger_parse": [...]}

    Exception:
        - 없음 (내부 예외는 로깅 후 빈 결과 반환)

    Description:
        - PENDING/PROCESSING 상태로 고착된 IssuanceTask / OcrTask / ClauseTask / 건축물대장 파싱 marker를 FAILED로 자동 정리합니다.
        - IssuanceTask: PENDING 5분 / WORKER_DEAD / PROCESSING 20분
        - OcrTask: PENDING 5분 / WORKER_DEAD / PROCESSING 30분
        - ClauseTask: PENDING 5분 / WORKER_DEAD / PROCESSING 10분
        - Ledger parse marker: PENDING 5분 / WORKER_DEAD / PROCESSING 30분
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
        dict: 정리된 태스크 ID 목록 {"issuance": [...], "ocr": [...], "clause": [...], "ledger_parse": [...]}

    Exception:
        - 없음 (예외 발생 시 로깅 후 빈 결과 반환)

    Description:
        - DB에서 PENDING/PROCESSING 상태의 IssuanceTask / OcrTask / ClauseTask와 건축물대장 파싱 marker를 조회합니다.
        - 모델별 분류 함수로 원인을 판정하고 해당 에러코드와 함께 FAILED로 변경합니다.
        - 모든 변경을 단일 트랜잭션으로 커밋합니다.
    """
    now = datetime.now(timezone.utc)
    issuance_ids: list[str] = []
    ocr_ids: list[str] = []
    clause_ids: list[str] = []
    ledger_parse_file_ids: list[str] = []

    # worker_id별 사망 태스크 집계용: {worker_id: {model_name: count}}
    # 예: {"issuance-worker-1": {"IssuanceTask": 2}}
    dead_worker_stats: dict[str, dict[str, int]] = {}

    try:
        async with session_factory() as session:
            active_statuses = [TaskStatusEnum.PENDING, TaskStatusEnum.PROCESSING]

            issuance_result = await session.execute(
                select(IssuanceTask).where(IssuanceTask.status.in_(active_statuses))
            )
            for task in issuance_result.scalars().all():
                error_code = _classify_stale_issuance_task(task, now, redis_client)
                if error_code is not None:
                    task.status = TaskStatusEnum.FAILED
                    task.error_code = error_code
                    issuance_ids.append(str(task.id))
                    logger.warning(
                        "Stale issuance task cleaned up: task_id=%s, error_code=%s, worker_id=%s",
                        task.id,
                        error_code,
                        task.worker_id,
                    )
                    if (
                        error_code == IssuanceErrorCodeEnum.WORKER_DEAD
                        and task.worker_id
                    ):
                        worker_id = task.worker_id
                        if worker_id not in dead_worker_stats:
                            dead_worker_stats[worker_id] = {}
                        dead_worker_stats[worker_id]["IssuanceTask"] = (
                            dead_worker_stats[worker_id].get("IssuanceTask", 0) + 1
                        )

            ocr_result = await session.execute(
                select(OcrTask).where(OcrTask.status.in_(active_statuses))
            )
            for task in ocr_result.scalars().all():
                error_code = _classify_stale_ocr_task(task, now, redis_client)
                if error_code is not None:
                    task.status = TaskStatusEnum.FAILED
                    task.error_code = error_code
                    ocr_ids.append(str(task.id))
                    logger.warning(
                        "Stale OCR task cleaned up: task_id=%s, error_code=%s, worker_id=%s",
                        task.id,
                        error_code,
                        task.worker_id,
                    )
                    if error_code == OcrErrorCodeEnum.WORKER_DEAD and task.worker_id:
                        worker_id = task.worker_id
                        if worker_id not in dead_worker_stats:
                            dead_worker_stats[worker_id] = {}
                        dead_worker_stats[worker_id]["OcrTask"] = (
                            dead_worker_stats[worker_id].get("OcrTask", 0) + 1
                        )

            clause_result = await session.execute(
                select(ClauseTask).where(ClauseTask.status.in_(active_statuses))
            )
            for task in clause_result.scalars().all():
                error_code = _classify_stale_clause_task(task, now, redis_client)
                if error_code is not None:
                    task.status = TaskStatusEnum.FAILED
                    task.error_code = error_code
                    clause_ids.append(str(task.id))
                    logger.warning(
                        "Stale clause task cleaned up: task_id=%s, error_code=%s, worker_id=%s",
                        task.id,
                        error_code,
                        task.worker_id,
                    )
                    if error_code == ClauseErrorCodeEnum.WORKER_DEAD and task.worker_id:
                        worker_id = task.worker_id
                        if worker_id not in dead_worker_stats:
                            dead_worker_stats[worker_id] = {}
                        dead_worker_stats[worker_id]["ClauseTask"] = (
                            dead_worker_stats[worker_id].get("ClauseTask", 0) + 1
                        )

            ledger_file_result = await session.execute(
                select(File).where(
                    File.document_type == DocumentTypeEnum.LEDGER,
                    File.file_role == FileRoleEnum.PRIMARY,
                    File.ocr_text.is_not(None),
                )
            )
            for file in ledger_file_result.scalars().all():
                error_code = _classify_stale_ledger_parse(file, now, redis_client)
                if error_code is not None:
                    worker_id = _ledger_parse_worker_id(file)
                    _mark_ledger_parse_failed(file, error_code)
                    ledger_parse_file_ids.append(str(file.id))
                    logger.warning(
                        "Stale ledger parse marker cleaned up: file_id=%s, error_code=%s, worker_id=%s",
                        file.id,
                        error_code,
                        worker_id,
                    )
                    if error_code == LEDGER_PARSE_WORKER_DEAD and worker_id:
                        if worker_id not in dead_worker_stats:
                            dead_worker_stats[worker_id] = {}
                        dead_worker_stats[worker_id]["LedgerParse"] = (
                            dead_worker_stats[worker_id].get("LedgerParse", 0) + 1
                        )

            await session.commit()

        # 모든 태스크 처리가 끝난 후 워커별 요약 알림 발송
        for worker_id, stats in dead_worker_stats.items():
            impact_desc = ", ".join(
                [f"{model} {count}건" for model, count in stats.items()]
            )
            send_discord_alert(
                title="워커 사망 감지",
                description=f"`{worker_id}` heartbeat 만료. 관련 태스크를 FAILED 처리합니다. ({impact_desc} 영향)",
                level="critical",
                fields={"worker_id": worker_id},
            )

    except Exception:
        logger.exception("cleanup_stale_tasks failed")

    return {
        "issuance": issuance_ids,
        "ocr": ocr_ids,
        "clause": clause_ids,
        "ledger_parse": ledger_parse_file_ids,
    }
