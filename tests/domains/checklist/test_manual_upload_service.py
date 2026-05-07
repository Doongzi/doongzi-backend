"""manual_upload_service.py 단위 테스트 — TD-272 수동 업로드 API."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.s3 import S3ObjectNotFoundError
from app.domains.checklist.exceptions import (
    ManualUploadDocumentTypeNotSupportedException,
    ManualUploadFileTooLargeException,
    ManualUploadInvalidContentTypeException,
    ManualUploadInvalidPdfException,
    ManualUploadObjectNotFoundException,
    ManualUploadPathMismatchException,
)
from app.domains.checklist.services.manual_upload_service import (
    MANUAL_UPLOAD_MAX_BYTES,
    complete_manual_upload,
    create_manual_upload_url,
)
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.models.analysis import File as FileModel
from app.models.enums import (
    ContractTypeEnum,
    DocumentTypeEnum,
    IssuanceTriggeredByEnum,
    PropertyTypeEnum,
    ProviderEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest, PropertyType
from app.models.user import User


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


async def _create_user(db_session: AsyncSession) -> User:
    suffix = uuid.uuid4().hex[:8]
    user = User(
        email=f"upload_{suffix}@example.com",
        nickname=f"업로더{suffix}",
        provider=ProviderEnum.LOCAL,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _create_nest(db_session: AsyncSession, user_id: uuid.UUID) -> Nest:
    result = await db_session.execute(
        select(PropertyType).where(PropertyType.code == PropertyTypeEnum.APARTMENT)
    )
    pt = result.scalar_one_or_none()
    if pt is None:
        pt = PropertyType(code=PropertyTypeEnum.APARTMENT, name="아파트")
        db_session.add(pt)
        await db_session.commit()
        await db_session.refresh(pt)

    nest = Nest(
        user_id=user_id,
        type_id=pt.id,
        address_road="서울특별시 강남구 테헤란로 1",
        contract_type=ContractTypeEnum.JEONSE,
        deposit=300000000,
        rent=0,
        name="수동 업로드 테스트 둥지",
    )
    db_session.add(nest)
    await db_session.commit()
    await db_session.refresh(nest)
    return nest


def _valid_head_response(size: int = 1024) -> dict:
    return {"ContentLength": size, "ContentType": "application/pdf"}


# ---------------------------------------------------------------------------
# create_manual_upload_url
# ---------------------------------------------------------------------------


class TestCreateManualUploadUrl:
    """create_manual_upload_url 테스트."""

    @pytest.mark.asyncio
    async def test_success_returns_upload_url_and_key_with_expected_prefix(
        self, db_session: AsyncSession
    ) -> None:
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)

        with patch(
            "app.domains.checklist.services.manual_upload_service.s3.generate_presigned_upload_url",
            return_value="https://example.com/presigned-put",
        ) as mock_presign:
            upload_url, s3_key = await create_manual_upload_url(
                db=db_session,
                nest_id=nest.id,
                user_id=user.id,
                doc_type=DocumentTypeEnum.LEDGER,
            )

        assert upload_url == "https://example.com/presigned-put"
        assert s3_key.startswith(f"manual-uploads/{user.id}/{nest.id}/ledger/")
        assert s3_key.endswith(".pdf")
        mock_presign.assert_called_once()
        # ContentType이 application/pdf로 서명에 포함되는지 검증
        assert mock_presign.call_args.kwargs["content_type"] == "application/pdf"

    @pytest.mark.asyncio
    async def test_nest_not_found_raises_404(self, db_session: AsyncSession) -> None:
        user = await _create_user(db_session)

        with pytest.raises(NestNotFoundException):
            await create_manual_upload_url(
                db=db_session,
                nest_id=uuid.uuid4(),
                user_id=user.id,
                doc_type=DocumentTypeEnum.REGISTRY,
            )

    @pytest.mark.asyncio
    async def test_other_user_raises_403(self, db_session: AsyncSession) -> None:
        owner = await _create_user(db_session)
        stranger = await _create_user(db_session)
        nest = await _create_nest(db_session, owner.id)

        with pytest.raises(NestPermissionException):
            await create_manual_upload_url(
                db=db_session,
                nest_id=nest.id,
                user_id=stranger.id,
                doc_type=DocumentTypeEnum.REGISTRY,
            )

    @pytest.mark.asyncio
    async def test_contract_doc_type_raises_400(self, db_session: AsyncSession) -> None:
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)

        with pytest.raises(ManualUploadDocumentTypeNotSupportedException):
            await create_manual_upload_url(
                db=db_session,
                nest_id=nest.id,
                user_id=user.id,
                doc_type=DocumentTypeEnum.CONTRACT,
            )


# ---------------------------------------------------------------------------
# complete_manual_upload
# ---------------------------------------------------------------------------


class TestCompleteManualUpload:
    """complete_manual_upload 테스트."""

    @staticmethod
    def _valid_key(user_id: uuid.UUID, nest_id: uuid.UUID, doc: str) -> str:
        return f"manual-uploads/{user_id}/{nest_id}/{doc}/{uuid.uuid4()}.pdf"

    @pytest.mark.asyncio
    async def test_success_creates_file_and_issuance_task(
        self, db_session: AsyncSession
    ) -> None:
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        s3_key = self._valid_key(user.id, nest.id, "ledger")

        with (
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.head_object",
                return_value=_valid_head_response(),
            ),
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.get_object_range",
                return_value=b"%PDF-1.4",
            ),
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.set_content_disposition_attachment",
            ) as mock_set_disp,
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.delete_object",
            ) as mock_delete,
        ):
            issuance_task = await complete_manual_upload(
                db=db_session,
                nest_id=nest.id,
                user_id=user.id,
                doc_type=DocumentTypeEnum.LEDGER,
                s3_key=s3_key,
            )

        assert issuance_task.status == TaskStatusEnum.SUCCESS
        assert issuance_task.triggered_by == IssuanceTriggeredByEnum.MANUAL_UPLOAD
        assert issuance_task.document_type == DocumentTypeEnum.LEDGER
        assert issuance_task.file_id is not None
        assert issuance_task.celery_task_id is None
        assert issuance_task.error_code is None
        assert issuance_task.visible_to_user_at is not None

        file_record = await db_session.get(FileModel, issuance_task.file_id)
        assert file_record is not None
        assert file_record.s3_url == s3_key
        assert file_record.document_type == DocumentTypeEnum.LEDGER

        mock_set_disp.assert_called_once()
        mock_delete.assert_not_called()

    @pytest.mark.asyncio
    async def test_other_user_raises_403(self, db_session: AsyncSession) -> None:
        owner = await _create_user(db_session)
        stranger = await _create_user(db_session)
        nest = await _create_nest(db_session, owner.id)
        s3_key = self._valid_key(owner.id, nest.id, "ledger")

        with pytest.raises(NestPermissionException):
            await complete_manual_upload(
                db=db_session,
                nest_id=nest.id,
                user_id=stranger.id,
                doc_type=DocumentTypeEnum.LEDGER,
                s3_key=s3_key,
            )

    @pytest.mark.asyncio
    async def test_s3_key_outside_prefix_raises_400(
        self, db_session: AsyncSession
    ) -> None:
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        foreign_s3_key = (
            f"manual-uploads/{uuid.uuid4()}/{nest.id}/ledger/{uuid.uuid4()}.pdf"
        )

        with pytest.raises(ManualUploadPathMismatchException):
            await complete_manual_upload(
                db=db_session,
                nest_id=nest.id,
                user_id=user.id,
                doc_type=DocumentTypeEnum.LEDGER,
                s3_key=foreign_s3_key,
            )

    @pytest.mark.asyncio
    async def test_s3_key_doc_type_mismatch_raises_400(
        self, db_session: AsyncSession
    ) -> None:
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        # LEDGER 경로인데 REGISTRY로 complete 시도
        wrong_doc_key = self._valid_key(user.id, nest.id, "ledger")

        with pytest.raises(ManualUploadPathMismatchException):
            await complete_manual_upload(
                db=db_session,
                nest_id=nest.id,
                user_id=user.id,
                doc_type=DocumentTypeEnum.REGISTRY,
                s3_key=wrong_doc_key,
            )

    @pytest.mark.asyncio
    async def test_object_not_uploaded_raises_400(
        self, db_session: AsyncSession
    ) -> None:
        """업로드 없이 complete가 호출되면 500이 아니라 400으로 응답해야 한다."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        s3_key = self._valid_key(user.id, nest.id, "ledger")

        with (
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.head_object",
                side_effect=S3ObjectNotFoundError(s3_key),
            ),
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.delete_object",
            ),
        ):
            with pytest.raises(ManualUploadObjectNotFoundException):
                await complete_manual_upload(
                    db=db_session,
                    nest_id=nest.id,
                    user_id=user.id,
                    doc_type=DocumentTypeEnum.LEDGER,
                    s3_key=s3_key,
                )

    @pytest.mark.asyncio
    async def test_file_size_exceeded_rolls_back_s3(
        self, db_session: AsyncSession
    ) -> None:
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        s3_key = self._valid_key(user.id, nest.id, "registry")

        with (
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.head_object",
                return_value=_valid_head_response(size=MANUAL_UPLOAD_MAX_BYTES + 1),
            ),
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.delete_object",
            ) as mock_delete,
        ):
            with pytest.raises(ManualUploadFileTooLargeException):
                await complete_manual_upload(
                    db=db_session,
                    nest_id=nest.id,
                    user_id=user.id,
                    doc_type=DocumentTypeEnum.REGISTRY,
                    s3_key=s3_key,
                )
        mock_delete.assert_called_once_with(s3_key)

    @pytest.mark.asyncio
    async def test_wrong_content_type_rolls_back_s3(
        self, db_session: AsyncSession
    ) -> None:
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        s3_key = self._valid_key(user.id, nest.id, "registry")

        with (
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.head_object",
                return_value={"ContentLength": 1024, "ContentType": "image/jpeg"},
            ),
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.delete_object",
            ) as mock_delete,
        ):
            with pytest.raises(ManualUploadInvalidContentTypeException):
                await complete_manual_upload(
                    db=db_session,
                    nest_id=nest.id,
                    user_id=user.id,
                    doc_type=DocumentTypeEnum.REGISTRY,
                    s3_key=s3_key,
                )
        mock_delete.assert_called_once_with(s3_key)

    @pytest.mark.asyncio
    async def test_invalid_magic_bytes_rolls_back_s3(
        self, db_session: AsyncSession
    ) -> None:
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        s3_key = self._valid_key(user.id, nest.id, "registry")

        with (
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.head_object",
                return_value=_valid_head_response(),
            ),
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.get_object_range",
                return_value=b"\xff\xd8\xff\xe0\x00",  # JPEG 매직바이트
            ),
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.delete_object",
            ) as mock_delete,
        ):
            with pytest.raises(ManualUploadInvalidPdfException):
                await complete_manual_upload(
                    db=db_session,
                    nest_id=nest.id,
                    user_id=user.id,
                    doc_type=DocumentTypeEnum.REGISTRY,
                    s3_key=s3_key,
                )
        mock_delete.assert_called_once_with(s3_key)

    @pytest.mark.asyncio
    async def test_issuance_task_row_exists_in_db(
        self, db_session: AsyncSession
    ) -> None:
        """complete 성공 후 IssuanceTask가 실제로 DB에 조회되는지 확인."""
        user = await _create_user(db_session)
        nest = await _create_nest(db_session, user.id)
        s3_key = self._valid_key(user.id, nest.id, "registry")

        with (
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.head_object",
                return_value=_valid_head_response(),
            ),
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.get_object_range",
                return_value=b"%PDF-",
            ),
            patch(
                "app.domains.checklist.services.manual_upload_service.s3.set_content_disposition_attachment",
            ),
        ):
            await complete_manual_upload(
                db=db_session,
                nest_id=nest.id,
                user_id=user.id,
                doc_type=DocumentTypeEnum.REGISTRY,
                s3_key=s3_key,
            )

        result = await db_session.execute(
            select(IssuanceTask).where(
                IssuanceTask.nest_id == nest.id,
                IssuanceTask.triggered_by == IssuanceTriggeredByEnum.MANUAL_UPLOAD,
            )
        )
        rows = result.scalars().all()
        assert len(rows) == 1
        assert rows[0].status == TaskStatusEnum.SUCCESS
        assert rows[0].document_type == DocumentTypeEnum.REGISTRY
