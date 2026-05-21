"""사용자 PDF 직접 업로드(Manual Upload) 서비스.

자동/수동 발급이 모두 실패했을 때, 사용자가 외부 사이트(세움터·정부24·인터넷등기소)에서
직접 받은 PDF를 시스템에 등록할 수 있는 Fallback 경로를 제공한다.

흐름 (S3 presigned PUT 3-step):
    1) create_manual_upload_url: 소유권/도큐타입 검증 후 presigned PUT URL과 s3_key 반환
    2) FE가 브라우저에서 S3로 직접 PUT 업로드
    3) complete_manual_upload: 소유권 재검증 + 파일 유효성 검증 후
       File row + IssuanceTask(MANUAL_UPLOAD, SUCCESS, visible) row를 한 트랜잭션으로 insert

저장 위치:
    manual-uploads/{user_id}/{nest_id}/{doc_lower}/{uuid}.pdf
"""

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import s3
from app.domains.checklist.exceptions import (
    ManualUploadDocumentTypeNotSupportedException,
    ManualUploadFileTooLargeException,
    ManualUploadInvalidContentTypeException,
    ManualUploadInvalidPdfException,
    ManualUploadObjectNotFoundException,
    ManualUploadPathMismatchException,
)
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.analysis import File
from app.models.enums import (
    DocumentTypeEnum,
    FileRoleEnum,
    IssuanceTriggeredByEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest
from app.domains.checklist.services.ledger_parse_service import request_ledger_parse
from app.domains.checklist.services.ocr_service import request_ocr

logger = logging.getLogger("checklist.manual_upload.service")

MANUAL_UPLOAD_KEY_PREFIX = "manual-uploads"
MANUAL_UPLOAD_CONTENT_TYPE = "application/pdf"
MANUAL_UPLOAD_MAX_BYTES = 10 * 1024 * 1024  # 10MB
MANUAL_UPLOAD_MAGIC_BYTES = b"%PDF-"
SUPPORTED_DOCUMENT_TYPES = {DocumentTypeEnum.REGISTRY, DocumentTypeEnum.LEDGER}


def _build_expected_prefix(
    user_id: uuid.UUID, nest_id: uuid.UUID, doc_type: DocumentTypeEnum
) -> str:
    """
    수동 업로드 S3 키의 허용 prefix를 생성합니다.

    Input:
        - user_id (uuid.UUID): 업로드 요청 사용자 ID
        - nest_id (uuid.UUID): 대상 둥지 ID
        - doc_type (DocumentTypeEnum): 문서 종류 (REGISTRY | LEDGER)

    Output:
        - str: "manual-uploads/{user_id}/{nest_id}/{doc_lower}/" 형태의 prefix

    Exception:
        - 없음
    """
    return f"{MANUAL_UPLOAD_KEY_PREFIX}/{user_id}/{nest_id}/{doc_type.value.lower()}/"


async def _load_owned_nest(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Nest:
    """
    대상 둥지를 조회하고 요청 사용자의 소유 권한을 검증합니다.

    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - nest_id (uuid.UUID): 조회할 둥지 ID
        - user_id (uuid.UUID): 요청 사용자 ID

    Output:
        - Nest: 소유 검증된 둥지 레코드

    Exception:
        - NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        - NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
    """
    nest = await db.get(Nest, nest_id)
    if nest is None:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()
    return nest


async def create_manual_upload_url(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
) -> tuple[str, str]:
    """
    수동 업로드용 S3 presigned PUT URL과 s3_key를 발급합니다.

    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - nest_id (uuid.UUID): 대상 둥지 ID
        - user_id (uuid.UUID): 요청 사용자 ID
        - doc_type (DocumentTypeEnum): 업로드할 문서 종류 (REGISTRY | LEDGER)

    Output:
        - tuple[str, str]: (upload_url, s3_key)

    Exception:
        - NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        - NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        - ManualUploadDocumentTypeNotSupportedException(400): CONTRACT 등 지원되지 않는 타입
        - InternalServerErrorException / RuntimeError: S3 presign 실패 시

    Description:
        - 소유권·문서 타입 검증 후 `manual-uploads/{user}/{nest}/{doc}/{uuid}.pdf` 키를 만든다.
        - presign 단계에서 ContentType을 서명에 포함하므로 FE는 동일 헤더로 PUT해야 한다.
    """
    if doc_type not in SUPPORTED_DOCUMENT_TYPES:
        raise ManualUploadDocumentTypeNotSupportedException()

    await _load_owned_nest(db, nest_id, user_id)

    prefix = _build_expected_prefix(user_id, nest_id, doc_type)
    s3_key = f"{prefix}{uuid.uuid4()}.pdf"

    upload_url = s3.generate_presigned_upload_url(
        s3_key=s3_key,
        content_type=MANUAL_UPLOAD_CONTENT_TYPE,
    )

    logger.info(
        "Manual upload presign issued: nest_id=%s, doc_type=%s, s3_key=%s",
        nest_id,
        doc_type,
        s3_key,
    )
    return upload_url, s3_key


def _verify_s3_key_ownership(
    s3_key: str,
    user_id: uuid.UUID,
    nest_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
) -> None:
    """
    클라이언트가 전달한 s3_key가 예상 prefix에 속하는지 검증합니다 (path traversal 차단).

    Input:
        - s3_key (str): 클라이언트가 전달한 S3 오브젝트 키
        - user_id (uuid.UUID): 요청 사용자 ID
        - nest_id (uuid.UUID): 대상 둥지 ID
        - doc_type (DocumentTypeEnum): 문서 종류 (REGISTRY | LEDGER)

    Output:
        - None

    Exception:
        - ManualUploadPathMismatchException(400): s3_key가 예상 prefix 밖이거나 tail에 '/', '..' 포함

    Description:
        - prefix 일치 여부와 tail segment의 path traversal 패턴을 검사합니다.
    """
    expected_prefix = _build_expected_prefix(user_id, nest_id, doc_type)
    if not s3_key.startswith(expected_prefix):
        logger.warning(
            "Manual upload path mismatch: s3_key=%s, expected_prefix=%s",
            s3_key,
            expected_prefix,
        )
        raise ManualUploadPathMismatchException()
    # prefix 이후 segment에 '/' 또는 '..'가 있으면 차단
    tail = s3_key[len(expected_prefix) :]
    if "/" in tail or ".." in tail or not tail.endswith(".pdf"):
        logger.warning("Manual upload path mismatch (tail): s3_key=%s", s3_key)
        raise ManualUploadPathMismatchException()


def _verify_uploaded_object(s3_key: str) -> None:
    """
    업로드된 S3 오브젝트의 크기·ContentType·매직바이트를 검증합니다.

    Input:
        - s3_key (str): 검증 대상 S3 오브젝트 키

    Output:
        - None

    Exception:
        - ManualUploadObjectNotFoundException(400): presign은 받았지만 PUT 업로드가 실제로
          완료되지 않아 S3에 오브젝트가 존재하지 않는 경우 (클라이언트 오류로 변환)
        - ManualUploadFileTooLargeException(400): ContentLength가 10MB 초과
        - ManualUploadInvalidContentTypeException(400): ContentType이 application/pdf 아님
        - ManualUploadInvalidPdfException(400): 앞 5바이트가 `%PDF-`가 아님

    Description:
        - HeadObject로 크기·ContentType을 확인하고, Range GET으로 PDF 매직바이트를 검증합니다.
    """
    try:
        meta = s3.head_object(s3_key)
    except s3.S3ObjectNotFoundError as e:
        raise ManualUploadObjectNotFoundException() from e

    size = meta.get("ContentLength", 0)
    if size > MANUAL_UPLOAD_MAX_BYTES:
        raise ManualUploadFileTooLargeException()

    content_type = meta.get("ContentType", "")
    if content_type != MANUAL_UPLOAD_CONTENT_TYPE:
        raise ManualUploadInvalidContentTypeException()

    head_bytes = s3.get_object_range(s3_key, len(MANUAL_UPLOAD_MAGIC_BYTES))
    if not head_bytes.startswith(MANUAL_UPLOAD_MAGIC_BYTES):
        raise ManualUploadInvalidPdfException()


async def complete_manual_upload(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    doc_type: DocumentTypeEnum,
    s3_key: str,
) -> IssuanceTask:
    """
    수동 업로드를 마무리하고 File + IssuanceTask(MANUAL_UPLOAD, SUCCESS, visible) 레코드를 생성합니다.

    Input:
        - db (AsyncSession): 데이터베이스 비동기 세션
        - nest_id (uuid.UUID): 대상 둥지 ID
        - user_id (uuid.UUID): 요청 사용자 ID
        - doc_type (DocumentTypeEnum): 업로드한 문서 종류 (REGISTRY | LEDGER)
        - s3_key (str): create_manual_upload_url이 반환했던 S3 키

    Output:
        - IssuanceTask: 생성된 수동 업로드 레코드
          (status=SUCCESS, triggered_by=MANUAL_UPLOAD, visible_to_user_at 기록)

    Exception:
        - NestNotFoundException(404) / NestPermissionException(403)
        - ManualUploadDocumentTypeNotSupportedException(400)
        - ManualUploadPathMismatchException(400): s3_key가 예상 prefix 밖
        - ManualUploadObjectNotFoundException(400): 업로드가 완료되지 않아 S3에 오브젝트가 없음
        - ManualUploadFileTooLargeException(400)
        - ManualUploadInvalidContentTypeException(400)
        - ManualUploadInvalidPdfException(400)

    Description:
        - 검증 단계(HeadObject / 매직바이트) 실패 시 업로드된 S3 오브젝트를 best-effort로 삭제한다.
        - Content-Disposition을 `attachment`로 재기록해 브라우저 인라인 렌더링을 차단한다.
        - 수동 업로드는 사용자 명시 액션이므로 생성 즉시 UI 노출 대상으로 기록한다.
        - DB 커밋 실패 시에도 S3 오브젝트를 best-effort로 정리한다.
    """
    if doc_type not in SUPPORTED_DOCUMENT_TYPES:
        raise ManualUploadDocumentTypeNotSupportedException()

    await _load_owned_nest(db, nest_id, user_id)
    _verify_s3_key_ownership(s3_key, user_id, nest_id, doc_type)

    try:
        _verify_uploaded_object(s3_key)
    except Exception:
        _best_effort_delete(s3_key, reason="verification failed")
        raise

    try:
        s3.set_content_disposition_attachment(
            s3_key,
            filename=f"{doc_type.value.lower()}.pdf",
        )
    except Exception:
        _best_effort_delete(s3_key, reason="content-disposition update failed")
        raise

    try:
        file_record = File(
            nest_id=nest_id,
            document_type=doc_type,
            ledger_type=None,
            file_role=FileRoleEnum.PRIMARY,
            s3_url=s3_key,
        )
        db.add(file_record)
        await db.flush()

        now = datetime.now(timezone.utc)
        issuance_task = IssuanceTask(
            nest_id=nest_id,
            document_type=doc_type,
            status=TaskStatusEnum.SUCCESS,
            triggered_by=IssuanceTriggeredByEnum.MANUAL_UPLOAD,
            file_id=file_record.id,
            visible_to_user_at=now,
            issued_at=now,
        )
        db.add(issuance_task)
        await db.commit()
        await db.refresh(issuance_task)
    except Exception:
        await db.rollback()
        _best_effort_delete(s3_key, reason="db commit failed")
        raise

    logger.info(
        "Manual upload completed: nest_id=%s, doc_type=%s, issuance_task_id=%s, file_id=%s",
        nest_id,
        doc_type,
        issuance_task.id,
        file_record.id,
    )

    if doc_type == DocumentTypeEnum.REGISTRY:
        try:
            await request_ocr(db, nest_id, file_record.id, user_id)
        except Exception:
            logger.exception(
                "OCR dispatch after manual upload failed: file_id=%s", file_record.id
            )
    elif doc_type == DocumentTypeEnum.LEDGER:
        try:
            await request_ledger_parse(db, nest_id, file_record.id, user_id)
        except Exception:
            logger.exception(
                "Ledger parse dispatch after manual upload failed: file_id=%s",
                file_record.id,
            )

    return issuance_task


def _best_effort_delete(s3_key: str, *, reason: str) -> None:
    """검증/커밋 실패 시 업로드된 S3 오브젝트를 best-effort로 정리합니다."""
    try:
        s3.delete_object(s3_key)
        logger.info("Manual upload rollback deleted S3 object: %s (%s)", s3_key, reason)
    except Exception:
        logger.exception(
            "Manual upload rollback failed to delete S3 object: %s (%s)", s3_key, reason
        )
