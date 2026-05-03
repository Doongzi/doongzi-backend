"""
backend.clause.batch_process_llm Celery task.

Celery chain의 두 번째 단계:
  clause.search (clause-worker) → [all_chunks] → backend.clause.batch_process_llm (backend worker)

Input:  all_chunks     (list[list[dict]]) — clause.search 배치 결과 (chain 자동 전달)
        clause_task_ids (list[str])        — public.clause_task PK 목록 (UUID 문자열, clause_index 순서와 1:1)
Output: None
"""

import asyncio
import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.celery_app import celery_app
from app.core.config import get_settings
from app.domains.clause.service import call_llm_and_save, sync_contract_analyze_status
from app.models.clause import ClauseTask
from app.models.enums import ClauseErrorCodeEnum, TaskStatusEnum

logger = logging.getLogger("clause.tasks")


@celery_app.task(name="backend.clause.batch_process_llm", bind=True, max_retries=1)
def batch_process_llm(
    self, all_chunks: list[list[dict]], clause_task_ids: list[str]
) -> None:
    """
    clause-worker 배치 RAG 결과를 받아 각 task에 대해 LLM 호출 후 ClauseAnalysis를 저장한다.
    각 task 독립적으로 처리: 성공 시 SUCCESS, 실패 시 FAILED + LLM_FAILED.
    """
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
        asyncio.run(
            _batch_process_llm_async(session_factory, all_chunks, clause_task_ids)
        )
    finally:
        asyncio.run(engine.dispose())


async def _batch_process_llm_async(
    session_factory: async_sessionmaker,
    all_chunks: list[list[dict]],
    clause_task_ids: list[str],
) -> None:
    touched_nest_ids: set[uuid.UUID] = set()

    for clause_task_id, chunks in zip(clause_task_ids, all_chunks):
        task_uuid = uuid.UUID(clause_task_id)
        llm_failed = False

        async with session_factory() as session:
            task = await session.get(ClauseTask, task_uuid)
            if not task:
                logger.error("ClauseTask not found: task_id=%s", clause_task_id)
                continue
            touched_nest_ids.add(task.nest_id)
            if task.status in (TaskStatusEnum.SUCCESS, TaskStatusEnum.FAILED):
                logger.info(
                    "ClauseTask already finalized, skip: task_id=%s status=%s",
                    clause_task_id,
                    task.status,
                )
                continue

            try:
                await call_llm_and_save(session, task, chunks)
                task.status = TaskStatusEnum.SUCCESS
                await session.commit()
            except Exception:
                llm_failed = True
                logger.exception("LLM processing failed: task_id=%s", clause_task_id)

        if llm_failed:
            async with session_factory() as session:
                task = await session.get(ClauseTask, task_uuid)
                if task:
                    touched_nest_ids.add(task.nest_id)
                    task.status = TaskStatusEnum.FAILED
                    task.error_code = ClauseErrorCodeEnum.LLM_FAILED
                    await session.commit()

    for nest_id in touched_nest_ids:
        async with session_factory() as session:
            try:
                await sync_contract_analyze_status(session, nest_id)
                await session.commit()
            except Exception:
                await session.rollback()
                logger.exception(
                    "sync_contract_analyze_status failed: nest_id=%s",
                    nest_id,
                )
