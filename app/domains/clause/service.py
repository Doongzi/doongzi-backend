"""
독소조항 분석 서비스.

흐름:
  [analyze_clauses]
  1. nest 존재/권한 검증
  2. 특약 문장별 ClauseTask(PENDING) 생성
  3. 단일 Celery chain 발행 (전체 문장을 하나의 배치로):
     clause.search (clause-worker) → backend.clause.batch_process_llm (backend worker)
     - clause-worker: 전체 task PROCESSING 전환 + worker_id 기록, 배치 RAG 결과 반환
     - backend worker: 각 task에 대해 LLM 호출, ClauseAnalysis 저장, SUCCESS/FAILED 기록

  [_call_llm_and_save]  ← backend.clause.batch_process_llm task 내부에서 호출
  4. clause-worker 결과(top-N chunks) 수신
  5. LLM 호출 (독소조항 판정)
  6. ClauseAnalysis INSERT

  [get_clause_task]
  7. 상태 조회 (단순 DB 조회)
"""

import json
import logging
import uuid

import openai
from celery import chain as celery_chain
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.celery_app import celery_app
from app.core.alerting import send_discord_alert
from app.core.config import get_settings
from app.core.exceptions import InternalServerErrorException
from app.domains.clause.exceptions import (
    ClauseTaskNotFoundException,
    ClauseUserRateLimitException,
)
from app.domains.clause.policy import (
    normalize_clause_analysis_targets,
)
from app.domains.clause.prompts import build_messages
from app.domains.checklist.factory.item_keys import CONTRACT_ANALYZE
from app.models.checklist import ChecklistStatus
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.clause import ClauseAnalysis, ClauseTask
from app.models.enums import (
    ChecklistStatusEnum,
    ClauseErrorCodeEnum,
    ClauseStatusEnum,
    TaskStatusEnum,
)
from app.models.nest import Nest
from app.domains.checklist.llm.client import get_llm_client

logger = logging.getLogger("clause.service")

CLAUSE_SEARCH_TASK = "clause.search"
CLAUSE_BATCH_PROCESS_LLM_TASK = "backend.clause.batch_process_llm"


async def get_latest_clause_tasks_by_input(
    db: AsyncSession,
    nest_id: uuid.UUID,
    clauses: list[str] | None,
) -> dict[str, ClauseTask]:
    """저장된 특약 텍스트별 최신 ClauseTask를 조회한다.

    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 둥지 ID
        clauses (list[str] | None): 매칭할 정규화된 특약 텍스트 목록

    Output:
        dict[str, ClauseTask]: input_clause를 key로 하는 최신 task 맵

    Description:
        Nest.clauses 순서로 응답을 재구성할 수 있도록 DB 조회 결과를 맵으로 반환한다.
        최신 판정은 created_at DESC, id DESC 순으로 결정한다.
    """
    if not clauses:
        return {}

    ranked = (
        select(
            ClauseTask.id.label("task_id"),
            ClauseTask.input_clause.label("input_clause"),
            func.row_number()
            .over(
                partition_by=[ClauseTask.nest_id, ClauseTask.input_clause],
                order_by=[ClauseTask.created_at.desc(), ClauseTask.id.desc()],
            )
            .label("rn"),
        )
        .where(
            ClauseTask.nest_id == nest_id,
            ClauseTask.input_clause.in_(clauses),
        )
        .subquery()
    )

    result = await db.execute(
        select(ClauseTask)
        .options(selectinload(ClauseTask.analysis))
        .join(ranked, ClauseTask.id == ranked.c.task_id)
        .where(ranked.c.rn == 1)
    )
    return {task.input_clause: task for task in result.scalars().all()}


async def sync_contract_analyze_status(
    db: AsyncSession,
    nest_id: uuid.UUID,
) -> None:
    """저장된 특약과 최신 분석 task 기준으로 CONTRACT_ANALYZE 상태를 동기화한다.

    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 동기화할 둥지 ID

    Output:
        None

    Exception:
        없음

    Description:
        - 저장된 특약이 없으면 TODO
        - 모든 저장 특약의 최신 task가 SUCCESS이면 SUCCESS
        - 하나라도 task가 없거나 PENDING/PROCESSING/FAILED이면 TODO
        호출자가 commit을 책임진다.
    """
    nest = await db.get(Nest, nest_id)
    if not nest:
        return

    checklist_status = await db.scalar(
        select(ChecklistStatus).where(
            ChecklistStatus.nest_id == nest_id,
            ChecklistStatus.item_key == CONTRACT_ANALYZE,
        )
    )
    if checklist_status is None:
        logger.warning(
            "CONTRACT_ANALYZE checklist row not found: nest_id=%s",
            nest_id,
        )
        return

    clauses = nest.clauses or []
    latest_by_clause = await get_latest_clause_tasks_by_input(db, nest_id, clauses)
    desired_status = ChecklistStatusEnum.TODO

    if clauses and all(
        (task := latest_by_clause.get(clause)) is not None
        and task.status == TaskStatusEnum.SUCCESS
        for clause in clauses
    ):
        desired_status = ChecklistStatusEnum.SUCCESS

    if checklist_status.status != desired_status:
        checklist_status.status = desired_status
        await db.flush()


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
        - ClauseInvalidInputException(400): 특약이 비어 있거나 저장된 Nest.clauses에 없는 경우
        - ClauseUserRateLimitException(429): 유저의 1시간 요청 횟수(10회) 초과

    Description:
        - 요청 특약은 `normalize_clause_analysis_targets`에서 정규화하고, 저장된 Nest.clauses의 부분집합인지 검증한다.
        - FE는 전체 특약 목록을 Nest에 저장한 뒤 새로 분석할 행만 보낼 수 있으므로 analyze 단계에서 Nest.clauses를 덮어쓰지 않는다.
    """
    nest = await db.get(Nest, nest_id)
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    normalized_clauses, normalized_saved_clauses = normalize_clause_analysis_targets(
        clauses,
        nest.clauses,
    )
    if nest.clauses != normalized_saved_clauses:
        nest.clauses = normalized_saved_clauses
        await db.flush()

    # 유저당 1시간 10회 rate limit (Redis)
    rate_key = f"clause:rate:user:{user_id}"
    count = await redis.incr(rate_key)
    if count == 1:
        await redis.expire(rate_key, 3600)
    if count > 10:
        raise ClauseUserRateLimitException()

    tasks = []
    for idx, clause_text in enumerate(normalized_clauses):
        task = ClauseTask(
            nest_id=nest_id,
            input_clause=clause_text,
            status=TaskStatusEnum.PENDING,
            clause_index=idx,
        )
        db.add(task)
        tasks.append(task)

    await db.flush()
    await sync_contract_analyze_status(db, nest_id)
    await db.commit()
    for task in tasks:
        await db.refresh(task)

    task_ids = [str(task.id) for task in tasks]
    clause_texts = [task.input_clause for task in tasks]

    # 단일 Celery chain 발행: clause.search(배치) → backend.clause.batch_process_llm
    try:
        job = celery_chain(
            celery_app.signature(
                CLAUSE_SEARCH_TASK,
                args=[task_ids, clause_texts],
                queue="clause",
            ),
            celery_app.signature(
                CLAUSE_BATCH_PROCESS_LLM_TASK,
                args=[task_ids],
            ),
        )
        job.apply_async()
    except Exception:
        for task in tasks:
            task.status = TaskStatusEnum.FAILED
            task.error_code = ClauseErrorCodeEnum.DISPATCH_FAILED
        await db.flush()
        await sync_contract_analyze_status(db, nest_id)
        logger.exception("clause dispatch failed: nest_id=%s", nest_id)

    await db.commit()
    return tasks


async def call_llm_and_save(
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
            response_format={"type": "json_object"},
        )
    except openai.RateLimitError as exc:
        send_discord_alert(
            title="OpenAI API quota 초과",
            description=f"OpenAI API 호출 중 `RateLimitError`가 발생했습니다. 크레딧을 확인하십시오.\n\n**에러 내용:** {exc}",
            level="critical",
        )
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
