import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.celery_app import celery_app
from app.domains.checklist.exceptions import FileNotFoundException
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.analysis import File
from app.models.enums import DocumentTypeEnum
from app.models.nest import Nest

logger = logging.getLogger("checklist.ledger_parse.service")

LEDGER_PARSE_TASK_NAME = "ledger.parse_building_ledger_pdf"
LEDGER_SCHEMA_VERSION = "building_ledger.v1"
LEDGER_PARSE_DISPATCH_FAILED = "LEDGER_PARSE_DISPATCH_FAILED"


def _ledger_type_value(file: File) -> str | None:
    return file.ledger_type.value if file.ledger_type is not None else None


def _parse_marker_payload(
    *,
    file_id: uuid.UUID,
    ledger_type: str | None,
    status: str,
    warnings: list[str] | None = None,
    error_code: str | None = None,
) -> dict[str, Any]:
    parse_quality: dict[str, Any] = {
        "status": status,
        "warnings": warnings or [],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if error_code is not None:
        parse_quality["error_code"] = error_code

    return {
        "schema_version": LEDGER_SCHEMA_VERSION,
        "document": {
            "document_type": DocumentTypeEnum.LEDGER.value,
            "ledger_type": ledger_type,
            "detected_ledger_type": None,
            "source_file_id": str(file_id),
        },
        "parse_quality": parse_quality,
    }


async def _load_context(
    db: AsyncSession,
    nest_id: uuid.UUID,
    file_id: uuid.UUID,
    user_id: uuid.UUID,
) -> tuple[Nest, File]:
    nest = await db.get(Nest, nest_id)
    if nest is None:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    file_result = await db.execute(
        select(File).where(
            File.id == file_id,
            File.nest_id == nest_id,
            File.document_type == DocumentTypeEnum.LEDGER,
        )
    )
    file = file_result.scalar_one_or_none()
    if file is None or file.s3_url is None:
        raise FileNotFoundException()
    return nest, file


async def request_ledger_parse(
    db: AsyncSession,
    nest_id: uuid.UUID,
    file_id: uuid.UUID,
    user_id: uuid.UUID,
) -> bool:
    """
    건축물대장 PDF 파싱 작업을 ledger-parser-worker에 발행합니다.

    dispatch 실패는 발급/업로드 성공을 되돌리지 않고 File.ocr_text에 FAILED marker로 남깁니다.
    """
    nest, file = await _load_context(db, nest_id, file_id, user_id)
    ledger_type = _ledger_type_value(file)
    s3_key = file.s3_url
    address_road = nest.address_road
    address_detail = nest.address_detail

    file.ocr_text = _parse_marker_payload(
        file_id=file.id,
        ledger_type=ledger_type,
        status="PENDING",
    )
    await db.commit()

    try:
        celery_app.send_task(
            LEDGER_PARSE_TASK_NAME,
            kwargs={
                "file_id": str(file.id),
                "s3_key": s3_key,
                "nest_id": str(nest.id),
                "ledger_type": ledger_type,
                "address_road": address_road,
                "address_detail": address_detail,
            },
            queue="ledger_parse",
        )
    except Exception:
        file.ocr_text = _parse_marker_payload(
            file_id=file.id,
            ledger_type=ledger_type,
            status="FAILED",
            warnings=[LEDGER_PARSE_DISPATCH_FAILED],
            error_code=LEDGER_PARSE_DISPATCH_FAILED,
        )
        await db.commit()
        logger.exception(
            "Ledger parse dispatch failed: nest_id=%s, file_id=%s",
            nest_id,
            file_id,
        )
        return False

    logger.info(
        "Ledger parse task dispatched: nest_id=%s, file_id=%s, dispatched_at=%s",
        nest_id,
        file_id,
        datetime.now(timezone.utc).isoformat(),
    )
    return True
