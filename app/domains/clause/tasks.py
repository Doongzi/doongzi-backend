"""
backend.clause.process_llm Celery task.

Celery chain의 두 번째 단계:
  clause.search (clause-worker) → [chunks] → backend.clause.process_llm (backend worker)

Input:  chunks         (list[dict]) — clause.search 결과 (chain 자동 전달)
        clause_task_id (str)        — public.clause_task PK (UUID 문자열)
Output: None
"""

import asyncio
import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.celery_app import celery_app
from app.core.config import get_settings
from app.domains.clause.service import _call_llm_and_save
from app.models.clause import ClauseTask
from app.models.enums import ClauseErrorCodeEnum, TaskStatusEnum

logger = logging.getLogger("clause.tasks")


@celery_app.task(name="backend.clause.process_llm", bind=True, max_retries=1)
def process_llm(self, chunks: list[dict], clause_task_id: str) -> None:
    """
    clause-worker RAG 결과를 받아 LLM 호출 후 ClauseAnalysis를 저장한다.
    성공 시 ClauseTask.status = SUCCESS, 실패 시 FAILED + LLM_FAILED.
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
        asyncio.run(_process_llm_async(session_factory, chunks, clause_task_id))
    finally:
        asyncio.run(engine.dispose())


async def _process_llm_async(
    session_factory: async_sessionmaker,
    chunks: list[dict],
    clause_task_id: str,
) -> None:
    task_uuid = uuid.UUID(clause_task_id)
    llm_failed = False

    async with session_factory() as session:
        task = await session.get(ClauseTask, task_uuid)
        if not task:
            logger.error("ClauseTask not found: task_id=%s", clause_task_id)
            return

        try:
            await _call_llm_and_save(session, task, chunks)
            task.status = TaskStatusEnum.SUCCESS
            await session.commit()
        except Exception:
            llm_failed = True
            logger.exception("LLM processing failed: task_id=%s", clause_task_id)

    if llm_failed:
        async with session_factory() as session:
            task = await session.get(ClauseTask, task_uuid)
            if task:
                task.status = TaskStatusEnum.FAILED
                task.error_code = ClauseErrorCodeEnum.LLM_FAILED
                await session.commit()
