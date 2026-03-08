import asyncio
import logging
import os
import tempfile
import uuid

from celery import Task, shared_task
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.models.analysis import File
from app.models.enums import DocumentTypeEnum, IssuanceErrorCodeEnum, TaskStatusEnum
from app.models.issuance import IssuanceTask

logger = logging.getLogger(__name__)

_task_engine = None
_task_session_factory = None
_task_engine_pid = None


def _get_task_session_factory() -> async_sessionmaker:
    """
    Return a task-local async session factory for Celery workers.

    In prefork mode, workers inherit module globals from the parent process.
    The regular app engine is created for FastAPI usage and is not safe to
    reuse across separate asyncio loops inside worker children. For Celery
    tasks we create a per-process engine lazily and disable pooling so a
    connection is not reused across different event loops.
    """
    global _task_engine, _task_session_factory, _task_engine_pid

    current_pid = os.getpid()
    if _task_session_factory is not None and _task_engine_pid == current_pid:
        return _task_session_factory

    settings = get_settings()
    _task_engine = create_async_engine(
        str(settings.database_url),
        echo=False,
        poolclass=NullPool,
        pool_pre_ping=True,
    )
    _task_session_factory = async_sessionmaker(
        bind=_task_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    _task_engine_pid = current_pid
    return _task_session_factory


async def _get_issuance_task(task_id: str) -> IssuanceTask | None:
    session_factory = _get_task_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            select(IssuanceTask).where(IssuanceTask.id == uuid.UUID(task_id))
        )
        return result.scalar_one_or_none()


async def _set_task_processing(task_id: str) -> str:
    session_factory = _get_task_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            select(IssuanceTask).where(IssuanceTask.id == uuid.UUID(task_id))
        )
        issuance_task = result.scalar_one_or_none()
        if issuance_task is None:
            raise RuntimeError(f"IssuanceTask not found: {task_id}")

        issuance_task.status = TaskStatusEnum.PROCESSING
        await session.commit()

        from app.models.nest import Nest

        nest = await session.get(Nest, issuance_task.nest_id)
        if nest is None:
            raise RuntimeError(f"Nest not found: {issuance_task.nest_id}")

        return nest.address_road


async def _save_success(
    task_id: str,
    nest_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
    s3_key: str,
) -> None:
    session_factory = _get_task_session_factory()
    async with session_factory() as session:
        file_record = File(
            nest_id=nest_id,
            document_type=doc_type,
            s3_url=s3_key,
        )
        session.add(file_record)
        await session.flush()

        result = await session.execute(
            select(IssuanceTask).where(IssuanceTask.id == uuid.UUID(task_id))
        )
        issuance_task = result.scalar_one()
        issuance_task.status = TaskStatusEnum.SUCCESS
        issuance_task.file_id = file_record.id

        await session.commit()


async def _save_failure(task_id: str, error_code: IssuanceErrorCodeEnum) -> None:
    session_factory = _get_task_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            select(IssuanceTask).where(IssuanceTask.id == uuid.UUID(task_id))
        )
        issuance_task = result.scalar_one_or_none()
        if issuance_task is None:
            return

        issuance_task.status = TaskStatusEnum.FAILED
        issuance_task.error_code = error_code
        await session.commit()


class AnalysisTask(Task):
    def on_failure(self, exc, task_id, args, kwargs, einfo):
        issuance_task_id = kwargs.get("issuance_task_id") or (args[0] if args else None)
        if not issuance_task_id:
            return

        try:
            asyncio.run(_save_failure(issuance_task_id, IssuanceErrorCodeEnum.UNKNOWN))
        except Exception:
            logger.exception(
                "on_failure 처리 중 오류 발생: issuance_task_id=%s", issuance_task_id
            )


async def _issue_registry_task_async(issuance_task_id: str) -> None:
    from app.core.s3 import build_s3_key, upload_file
    from app.domains.checklist.utils.automatic_issuance.registry_issuance import (
        DuplicatePaymentError,
        SimpleIrosBot,
    )

    logger.info("등기부등본 발급 태스크 시작: issuance_task_id=%s", issuance_task_id)

    address = await _set_task_processing(issuance_task_id)
    issuance_task = await _get_issuance_task(issuance_task_id)
    if issuance_task is None:
        raise RuntimeError(f"IssuanceTask not found: {issuance_task_id}")

    nest_id = str(issuance_task.nest_id)

    with tempfile.TemporaryDirectory() as tmp_dir:
        bot = SimpleIrosBot(headless=True, download_dir=tmp_dir)
        try:
            pdf_path = bot.run(address)

            if not pdf_path:
                logger.error(
                    "등기부등본 발급 실패 (pdf_path=None): %s", issuance_task_id
                )
                await _save_failure(issuance_task_id, IssuanceErrorCodeEnum.UNKNOWN)
                return

            s3_key = build_s3_key(nest_id, "registry", bot.timestamp)
            upload_file(pdf_path, s3_key)

            await _save_success(
                issuance_task_id,
                issuance_task.nest_id,
                DocumentTypeEnum.REGISTRY,
                s3_key,
            )
            logger.info(
                "등기부등본 발급 성공: issuance_task_id=%s, s3_key=%s",
                issuance_task_id,
                s3_key,
            )
        except DuplicatePaymentError:
            logger.warning("중복결제 감지: issuance_task_id=%s", issuance_task_id)
            await _save_failure(
                issuance_task_id, IssuanceErrorCodeEnum.DUPLICATE_PAYMENT
            )
        finally:
            bot.quit()


async def _issue_ledger_task_async(issuance_task_id: str) -> None:
    from app.core.s3 import build_s3_key, upload_file
    from app.domains.checklist.utils.building_ledger.building_ledger_issuance import (
        BuildingLedgerBot,
    )

    logger.info("건축물대장 발급 태스크 시작: issuance_task_id=%s", issuance_task_id)

    address = await _set_task_processing(issuance_task_id)
    issuance_task = await _get_issuance_task(issuance_task_id)
    if issuance_task is None:
        raise RuntimeError(f"IssuanceTask not found: {issuance_task_id}")

    nest_id = str(issuance_task.nest_id)

    with tempfile.TemporaryDirectory() as tmp_dir:
        bot = BuildingLedgerBot(headless=True, pdf_dir=tmp_dir)
        try:
            pdf_path = bot.run(address)

            if not pdf_path:
                logger.error(
                    "건축물대장 발급 실패 (pdf_path=None): %s", issuance_task_id
                )
                await _save_failure(issuance_task_id, IssuanceErrorCodeEnum.UNKNOWN)
                return

            s3_key = build_s3_key(nest_id, "ledger", bot.timestamp)
            upload_file(pdf_path, s3_key)

            await _save_success(
                issuance_task_id,
                issuance_task.nest_id,
                DocumentTypeEnum.LEDGER,
                s3_key,
            )
            logger.info(
                "건축물대장 발급 성공: issuance_task_id=%s, s3_key=%s",
                issuance_task_id,
                s3_key,
            )
        finally:
            bot.quit()


@shared_task(
    bind=True,
    base=AnalysisTask,
    name="checklist.issue_registry_task",
)
def issue_registry_task(self, issuance_task_id: str) -> None:
    asyncio.run(_issue_registry_task_async(issuance_task_id))


@shared_task(
    bind=True,
    base=AnalysisTask,
    name="checklist.issue_ledger_task",
)
def issue_ledger_task(self, issuance_task_id: str) -> None:
    asyncio.run(_issue_ledger_task_async(issuance_task_id))
