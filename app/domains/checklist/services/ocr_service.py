import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.celery_app import celery_app
from app.core.exceptions import InternalServerErrorException
from app.domains.checklist.exceptions import FileNotFoundException
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.analysis import File
from app.models.enums import OcrErrorCodeEnum, TaskStatusEnum
from app.models.nest import Nest
from app.models.ocr import OcrTask

logger = logging.getLogger("checklist.ocr.service")

# [현재 미사용 — 향후 PDF 업로드 API 연동 시 호출 예정]
#
# 현재는 호출하는 곳이 없지만, 아래 시나리오에서 사용될 예정입니다:
#
# [예정된 연동]
#   사용자가 직접 등기부등본 PDF를 업로드하는 API 구현 시,
#   해당 API에서 S3 저장 + File 레코드 생성 후 request_ocr()을 호출합니다.
#
#   예시:
#     # 업로드 API 내부
#     file = create_file_record(s3_url=...)   # File 레코드 생성
#     await request_ocr(db, nest_id, file.id, user_id)  # OCR 큐잉
#
# [기존 issuance 워커와의 차이]
#   issuance 워커가 발급 완료 후 OcrTask 생성 + send_task를 직접 수행.
#   이 함수는 이 작업을 백엔드로 가져와 백엔드에서 PDF업로드 후 OCR작업 발행을 수행하기 위한 것입니다.

OCR_TASK_NAME = "ocr.process_registry_document"


async def request_ocr(
    db: AsyncSession,
    nest_id: uuid.UUID,
    file_id: uuid.UUID,
    user_id: uuid.UUID,
) -> OcrTask:
    """
    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - nest_id (uuid.UUID): OCR 대상 둥지 ID
        - file_id (uuid.UUID): OCR 대상 파일 ID
        - user_id (uuid.UUID): 요청 사용자 ID

    Output:
        - OcrTask: 새로 생성했거나 재사용한 OCR 작업 레코드

    Exception:
        - NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        - NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        - FileNotFoundException(404): file_id가 없거나 해당 둥지 소속이 아닌 경우
        - InternalServerErrorException(500): Celery 작업 dispatch에 실패한 경우

    Description:
        - 둥지 존재 여부와 소유 권한을 먼저 검증합니다.
        - file_id로 파일을 조회하고 해당 둥지 소속인지 확인합니다.
        - 같은 file_id에 대해 PROCESSING 중인 작업이 있으면 재사용합니다.
        - PENDING 작업이 있으면 재사용합니다.
        - 재사용 가능한 작업이 없으면 새 OcrTask(PENDING)를 생성하고 Celery 큐에 발행합니다.
        - dispatch 실패 시 OcrTask를 DISPATCH_FAILED로 마킹합니다.
    """
    nest = await db.get(Nest, nest_id)
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    file_result = await db.execute(
        select(File).where(File.id == file_id, File.nest_id == nest_id)
    )
    file = file_result.scalar_one_or_none()
    if not file:
        raise FileNotFoundException()

    active_result = await db.execute(
        select(OcrTask)
        .where(
            OcrTask.file_id == file_id,
            OcrTask.status.in_((TaskStatusEnum.PROCESSING, TaskStatusEnum.PENDING)),
        )
        .order_by(OcrTask.created_at.desc())
        .limit(1)
    )
    active_task = active_result.scalar_one_or_none()
    if active_task is not None:
        logger.info(
            "Reusing active ocr task: file_id=%s, task_id=%s, status=%s",
            file_id,
            active_task.id,
            active_task.status,
        )
        return active_task

    ocr_task = OcrTask(
        nest_id=nest_id,
        file_id=file_id,
        status=TaskStatusEnum.PENDING,
    )
    db.add(ocr_task)
    await db.commit()
    await db.refresh(ocr_task)

    try:
        celery_app.send_task(
            OCR_TASK_NAME,
            kwargs={
                "file_id": str(file_id),
                "s3_key": file.s3_url,
                "ocr_task_id": str(ocr_task.id),
            },
            queue="ocr",
        )
    except Exception as exc:
        ocr_task.status = TaskStatusEnum.FAILED
        ocr_task.error_code = OcrErrorCodeEnum.DISPATCH_FAILED
        await db.commit()
        logger.exception(
            "OCR dispatch failed: ocr_task_id=%s, file_id=%s",
            ocr_task.id,
            file_id,
        )
        raise InternalServerErrorException("OCR 작업 생성에 실패했습니다.") from exc

    logger.info(
        "OCR task created: ocr_task_id=%s, file_id=%s",
        ocr_task.id,
        file_id,
    )
    return ocr_task
