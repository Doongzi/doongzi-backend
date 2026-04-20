"""
독소조항 분석 서비스.

흐름:
  [analyze_clauses]
  1. nest 존재/권한 검증
  2. 특약 문장별 ClauseTask(PENDING) 생성
  3. Celery chain 발행:
     clause.search (clause-worker) → backend.clause.process_llm (backend worker)

  [_call_llm_and_save]  ← backend.clause.process_llm task 내부에서 호출
  4. clause-worker 결과(top-N chunks) 수신
  5. LLM 호출 (독소조항 판정)
  6. ClauseAnalysis INSERT

  [get_clause_task]
  7. 상태 조회 (단순 DB 조회, 폴링 없음)
"""

import json
import logging
import uuid

import openai
from celery import chain as celery_chain
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.celery_app import celery_app
from app.core.config import get_settings
from app.core.exceptions import InternalServerErrorException
from app.domains.clause.exceptions import (
    ClauseTaskNotFoundException,
    ClauseUserRateLimitException,
)
from app.domains.clause.prompts import build_messages
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.clause import ClauseAnalysis, ClauseTask
from app.models.enums import ClauseErrorCodeEnum, ClauseStatusEnum, TaskStatusEnum
from app.models.nest import Nest
from app.domains.checklist.llm.client import get_llm_client

logger = logging.getLogger("clause.service")

CLAUSE_SEARCH_TASK = "clause.search"
CLAUSE_PROCESS_LLM_TASK = "backend.clause.process_llm"


async def analyze_clauses(
    db: AsyncSession,
    redis: Redis,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    clauses: list[str],
) -> list[ClauseTask]:
    """
    Input:
        - db: 비동기 세션
        - redis: 비동기 Redis 클라이언트 (rate limit 관리)
        - nest_id: 분석 대상 둥지 ID
        - user_id: 요청 사용자 ID
        - clauses: 분석할 특약 문장 목록

    Output:
        - list[ClauseTask]: 생성된 task 목록 (PENDING 상태)

    Exception:
        - NestNotFoundException(404)
        - NestPermissionException(403)
        - ClauseUserRateLimitException(429): 유저의 1시간 요청 횟수(10회) 초과
    """
    nest = await db.get(Nest, nest_id)
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    # 유저당 1시간 10회 rate limit (Redis)
    rate_key = f"clause:rate:user:{user_id}"
    count = await redis.incr(rate_key)
    if count == 1:
        await redis.expire(rate_key, 3600)
    if count > 10:
        raise ClauseUserRateLimitException()

    tasks = []
    for idx, clause_text in enumerate(clauses):
        task = ClauseTask(
            nest_id=nest_id,
            input_clause=clause_text,
            status=TaskStatusEnum.PENDING,
            clause_index=idx,
        )
        db.add(task)
        tasks.append(task)

    await db.commit()
    for task in tasks:
        await db.refresh(task)

    # 입력 전체를 하나의 Celery task로 발행해 워커 하나가 전담하도록 함
    try:
        celery_result = celery_app.send_task(
            CLAUSE_SEARCH_TASK,
            args=[clauses],
            queue="clause",
        )
        for task in tasks:
            task.celery_task_id = celery_result.id
    except Exception:
        for task in tasks:
    # Celery chain 발행: clause.search → backend.clause.process_llm
    for task in tasks:
        try:
            job = celery_chain(
                celery_app.signature(
                    CLAUSE_SEARCH_TASK,
                    args=[str(task.id), task.input_clause],
                    queue="clause",
                ),
                celery_app.signature(
                    CLAUSE_PROCESS_LLM_TASK,
                    args=[str(task.id)],
                ),
            )
            result = job.apply_async()
            task.celery_task_id = result.id
        except Exception:
            task.status = TaskStatusEnum.FAILED
            task.error_code = ClauseErrorCodeEnum.DISPATCH_FAILED
        logger.exception("clause dispatch failed: nest_id=%s", nest_id)

    await db.commit()
    return tasks


async def poll_and_process(
    db: AsyncSession,
    clause_task_id: uuid.UUID,
) -> ClauseTask:
    """
    clause-worker 완료 여부를 확인하고 완료됐으면 LLM 호출 후 결과를 저장.

    Input:
        - db: 비동기 세션
        - clause_task_id: 처리할 ClauseTask ID

    Output:
        - ClauseTask: 최신 상태의 task

    Exception:
        - ClauseTaskNotFoundException(404)
        - InternalServerErrorException(500): LLM 호출 또는 저장 실패
    """
    task = await db.get(ClauseTask, clause_task_id)
    if not task:
        raise ClauseTaskNotFoundException()

    # 이미 완료된 task는 스킵
    if task.status in (TaskStatusEnum.SUCCESS, TaskStatusEnum.FAILED):
        return task

    if not task.celery_task_id:
        return task

    celery_result = AsyncResult(task.celery_task_id, app=celery_app)

    # result_expires(1시간) 이후 Celery 결과가 삭제되면 ready()가 영원히 False를 반환함.
    # PROCESSING 상태에서 Celery가 PENDING으로 보이고 1시간 이상 경과했으면 만료로 판단.
    if (
        celery_result.state == "PENDING"
        and task.status == TaskStatusEnum.PROCESSING
        and datetime.now(UTC) - task.updated_at > timedelta(hours=1)
    ):
        task.status = TaskStatusEnum.FAILED
        task.error_code = ClauseErrorCodeEnum.RESULT_EXPIRED
        await db.commit()
        logger.warning("clause task stuck (result expired): task_id=%s", task.id)
        return task

    if not celery_result.ready():
        task.status = TaskStatusEnum.PROCESSING
        await db.commit()
        return task

    if celery_result.failed():
        task.status = TaskStatusEnum.FAILED
        task.error_code = ClauseErrorCodeEnum.ANALYSIS_FAILED
        await db.commit()
        logger.error("clause worker failed: task_id=%s", task.id)
        return task

    batch_result: list[list[dict]] = celery_result.result or []
    chunks: list[dict] = batch_result[task.clause_index] if batch_result else []

    try:
        await _call_llm_and_save(db, task, chunks)
    except Exception as exc:
        task.status = TaskStatusEnum.FAILED
        task.error_code = ClauseErrorCodeEnum.SAVE_FAILED
        await db.commit()
        logger.exception("clause llm/save failed: task_id=%s", task.id)
        raise InternalServerErrorException(
            "독소조항 분석 결과 저장에 실패했습니다."
        ) from exc

    task.status = TaskStatusEnum.SUCCESS
    await db.commit()
    await db.refresh(task)
    return task


async def _call_llm_and_save(
    db: AsyncSession,
    task: ClauseTask,
    chunks: list[dict],
) -> ClauseAnalysis:
    """LLM 호출 후 ClauseAnalysis INSERT. 커밋은 호출자 책임."""
    settings = get_settings()
    client = get_llm_client()

    messages = build_messages(task.input_clause, chunks)

    try:
        response = await client.chat.completions.create(
            model=settings.LLM_MODEL,
            messages=messages,
            temperature=0,
            response_format={"type": "json_object"},
        )
    except openai.RateLimitError as exc:
        raise InternalServerErrorException("LLM API 한도 초과") from exc
    except openai.APIError as exc:
        raise InternalServerErrorException("LLM API 오류") from exc

    try:
        output = json.loads(response.choices[0].message.content or "{}")
    except json.JSONDecodeError as exc:
        raise InternalServerErrorException("LLM 응답 파싱 실패") from exc

    _STATUS_MAP = {
        "독소(강행규정 위반)": ClauseStatusEnum.TOXIC_MANDATORY,
        "독소(상황에 따라 유효)": ClauseStatusEnum.TOXIC_CONDITIONAL,
        "주의": ClauseStatusEnum.CAUTION,
        "정상": ClauseStatusEnum.NORMAL,
    }
    raw_status = output.get("status", "").strip()
    status = _STATUS_MAP.get(raw_status)
    if status is None:
        logger.warning(
            "clause LLM returned unknown status=%r, task_id=%s",
            raw_status,
            task.id,
        )
        status = ClauseStatusEnum.CAUTION

    analysis = ClauseAnalysis(
        task_id=task.id,
        status=status,
        category=output.get("category"),
        legal_basis=output.get("legal_basis"),
        explanation=output.get("explanation", ""),
        tenant_advice=output.get("tenant_advice"),
        rag_sources=[{"content": c["content"], "title": c["title"]} for c in chunks],
        model_used=response.model,
    )
    db.add(analysis)
    return analysis


async def get_clause_task(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    clause_task_id: uuid.UUID,
) -> ClauseTask:
    """
    Input:
        - db, nest_id, user_id, clause_task_id

    Output:
        - ClauseTask (analysis 포함)

    Exception:
        - NestNotFoundException(404)
        - NestPermissionException(403)
        - ClauseTaskNotFoundException(404)
    """
    nest = await db.get(Nest, nest_id)
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    result = await db.execute(
        select(ClauseTask)
        .options(selectinload(ClauseTask.analysis))
        .where(ClauseTask.id == clause_task_id, ClauseTask.nest_id == nest_id)
    )
    task = result.scalar_one_or_none()
    if not task:
        raise ClauseTaskNotFoundException()

    return task
