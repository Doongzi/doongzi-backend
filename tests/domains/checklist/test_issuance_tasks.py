import uuid
from unittest.mock import ANY, AsyncMock, MagicMock, patch

from app.domains.checklist.tasks import issue_ledger_task, issue_registry_task
from app.domains.checklist.utils.automatic_issuance.registry_issuance import (
    DuplicatePaymentError,
)
from app.models.enums import DocumentTypeEnum, IssuanceErrorCodeEnum


def test_issue_registry_task_success_flow() -> None:
    issuance_task_uuid = uuid.uuid4()
    issuance_task_id = str(issuance_task_uuid)
    nest_id = uuid.uuid4()
    file_id = uuid.uuid4()
    mock_bot = MagicMock()
    mock_bot.run.return_value = "C:\\temp\\registry.pdf"
    mock_bot.timestamp = "20260309_010203"

    with (
        patch(
            "app.domains.checklist.tasks._set_task_processing",
            new=AsyncMock(
                return_value=(
                    "서울특별시 금천구 디지털로12길 15",
                    "제11층 제1130호",
                    nest_id,
                )
            ),
        ),
        patch(
            "app.domains.checklist.tasks._save_success",
            new=AsyncMock(return_value=file_id),
        ) as mock_save_success,
        patch("app.domains.checklist.tasks.upload_file") as mock_upload,
        patch(
            "app.domains.checklist.tasks.build_s3_key",
            return_value="issuance/test/registry.pdf",
        ) as mock_build_key,
        patch(
            "app.domains.checklist.tasks.SimpleIrosBot",
            return_value=mock_bot,
        ) as mock_bot_cls,
        patch(
            "app.domains.checklist.tasks.celery_app.send_task",
        ) as mock_send_task,
        patch(
            "app.domains.checklist.tasks._create_pending_ocr_task",
            new=AsyncMock(return_value=uuid.uuid4()),
        ) as mock_create_pending,
        patch(
            "app.domains.checklist.tasks._update_ocr_celery_task_id",
            new=AsyncMock(),
        ) as mock_update_celery_id,
    ):
        issue_registry_task.run(issuance_task_id)

    mock_bot_cls.assert_called_once()
    assert mock_bot_cls.call_args.kwargs["headless"] is True
    assert "download_dir" in mock_bot_cls.call_args.kwargs
    mock_upload.assert_called_once_with(
        "C:\\temp\\registry.pdf",
        "issuance/test/registry.pdf",
    )
    mock_build_key.assert_called_once_with(
        nest_id,
        "registry",
        "20260309_010203",
    )
    mock_save_success.assert_awaited_once_with(
        issuance_task_uuid,
        nest_id,
        DocumentTypeEnum.REGISTRY,
        "issuance/test/registry.pdf",
    )
    mock_create_pending.assert_awaited_once_with(nest_id, file_id)
    mock_send_task.assert_called_once_with(
        "ocr.process_registry_document",
        kwargs={"file_id": str(file_id), "s3_key": "issuance/test/registry.pdf"},
        queue="ocr",
    )
    mock_update_celery_id.assert_awaited_once()
    mock_bot.quit.assert_called_once()


def test_issue_registry_task_skips_when_task_is_not_pending() -> None:
    issuance_task_uuid = uuid.uuid4()
    issuance_task_id = str(issuance_task_uuid)

    with (
        patch(
            "app.domains.checklist.tasks._set_task_processing",
            new=AsyncMock(return_value=None),
        ) as mock_set_processing,
        patch(
            "app.domains.checklist.tasks.SimpleIrosBot",
        ) as mock_bot_cls,
    ):
        issue_registry_task.run(issuance_task_id)

    mock_set_processing.assert_awaited_once_with(issuance_task_uuid)
    mock_bot_cls.assert_not_called()


def test_issue_registry_task_handles_duplicate_payment() -> None:
    issuance_task_uuid = uuid.uuid4()
    issuance_task_id = str(issuance_task_uuid)
    nest_id = uuid.uuid4()
    mock_bot = MagicMock()
    mock_bot.run.side_effect = DuplicatePaymentError()

    with (
        patch(
            "app.domains.checklist.tasks._set_task_processing",
            new=AsyncMock(
                return_value=(
                    "서울특별시 금천구 디지털로12길 15",
                    "제11층 제1130호",
                    nest_id,
                )
            ),
        ),
        patch(
            "app.domains.checklist.tasks._mark_failure",
            new=AsyncMock(),
        ) as mock_mark_failure,
        patch(
            "app.domains.checklist.tasks.SimpleIrosBot",
            return_value=mock_bot,
        ),
    ):
        issue_registry_task.run(issuance_task_id)

    mock_mark_failure.assert_awaited_once_with(
        issuance_task_uuid,
        IssuanceErrorCodeEnum.DUPLICATE_PAYMENT,
    )
    mock_bot.quit.assert_called_once()


def test_issue_registry_task_marks_automation_failed_when_pdf_missing() -> None:
    issuance_task_uuid = uuid.uuid4()
    issuance_task_id = str(issuance_task_uuid)
    nest_id = uuid.uuid4()
    mock_bot = MagicMock()
    mock_bot.run.return_value = None

    with (
        patch(
            "app.domains.checklist.tasks._set_task_processing",
            new=AsyncMock(
                return_value=(
                    "서울특별시 금천구 디지털로12길 15",
                    "제11층 제1130호",
                    nest_id,
                )
            ),
        ),
        patch(
            "app.domains.checklist.tasks._mark_failure",
            new=AsyncMock(),
        ) as mock_mark_failure,
        patch(
            "app.domains.checklist.tasks.SimpleIrosBot",
            return_value=mock_bot,
        ),
    ):
        issue_registry_task.run(issuance_task_id)

    mock_mark_failure.assert_awaited_once_with(
        issuance_task_uuid,
        IssuanceErrorCodeEnum.AUTOMATION_FAILED,
    )
    mock_bot.quit.assert_called_once()


def test_issue_registry_task_ocr_dispatch_failure_does_not_affect_issuance_success() -> (
    None
):
    """OCR 큐 발행 실패 시 발급 결과(SUCCESS)는 유지되고 _mark_failure는 호출되지 않아야 한다."""
    issuance_task_uuid = uuid.uuid4()
    issuance_task_id = str(issuance_task_uuid)
    nest_id = uuid.uuid4()
    file_id = uuid.uuid4()
    mock_bot = MagicMock()
    mock_bot.run.return_value = "C:\\temp\\registry.pdf"
    mock_bot.timestamp = "20260309_010203"

    with (
        patch(
            "app.domains.checklist.tasks._set_task_processing",
            new=AsyncMock(
                return_value=(
                    "서울특별시 금천구 디지털로12길 15",
                    "제11층 제1130호",
                    nest_id,
                )
            ),
        ),
        patch(
            "app.domains.checklist.tasks._save_success",
            new=AsyncMock(return_value=file_id),
        ) as mock_save_success,
        patch("app.domains.checklist.tasks.upload_file"),
        patch(
            "app.domains.checklist.tasks.build_s3_key",
            return_value="issuance/test/registry.pdf",
        ),
        patch(
            "app.domains.checklist.tasks.SimpleIrosBot",
            return_value=mock_bot,
        ),
        patch(
            "app.domains.checklist.tasks.celery_app.send_task",
            side_effect=Exception("Redis connection error"),
        ) as mock_send_task,
        patch(
            "app.domains.checklist.tasks._mark_failure",
            new=AsyncMock(),
        ) as mock_mark_failure,
        patch(
            "app.domains.checklist.tasks._create_pending_ocr_task",
            new=AsyncMock(return_value=uuid.uuid4()),
        ),
        patch(
            "app.domains.checklist.tasks._mark_ocr_dispatch_failed",
            new=AsyncMock(),
        ) as mock_mark_ocr_failed,
        patch("app.domains.checklist.tasks.asyncio.sleep", new=AsyncMock()),
    ):
        issue_registry_task.run(issuance_task_id)

    mock_save_success.assert_awaited_once()
    assert mock_send_task.call_count == 3  # 최초 1회 + 재시도 2회
    mock_mark_failure.assert_not_called()
    mock_mark_ocr_failed.assert_awaited_once()
    mock_bot.quit.assert_called_once()


def test_issue_ledger_task_success_flow() -> None:
    issuance_task_uuid = uuid.uuid4()
    issuance_task_id = str(issuance_task_uuid)
    nest_id = uuid.uuid4()
    mock_bot = MagicMock()
    mock_bot.run.return_value = "C:\\temp\\ledger.pdf"
    mock_bot.timestamp = "20260309_010203"

    with (
        patch(
            "app.domains.checklist.tasks._set_task_processing",
            new=AsyncMock(
                return_value=(
                    "서울특별시 금천구 디지털로12길 15",
                    "제11층 제1130호",
                    nest_id,
                )
            ),
        ),
        patch(
            "app.domains.checklist.tasks._save_success",
            new=AsyncMock(),
        ) as mock_save_success,
        patch("app.domains.checklist.tasks.upload_file") as mock_upload,
        patch(
            "app.domains.checklist.tasks.build_s3_key",
            return_value="issuance/test/ledger.pdf",
        ) as mock_build_key,
        patch(
            "app.domains.checklist.tasks.BuildingLedgerBot",
            return_value=mock_bot,
        ) as mock_bot_cls,
        patch(
            "time.strftime",
            return_value="20260309_010203",
        ),
    ):
        issue_ledger_task.run(issuance_task_id)

    mock_bot_cls.assert_called_once_with(headless=True, pdf_dir=ANY)
    mock_upload.assert_called_once_with(
        "C:\\temp\\ledger.pdf",
        "issuance/test/ledger.pdf",
    )
    mock_build_key.assert_called_once_with(
        nest_id,
        "ledger",
        "20260309_010203",
    )
    mock_save_success.assert_awaited_once_with(
        issuance_task_uuid,
        nest_id,
        DocumentTypeEnum.LEDGER,
        "issuance/test/ledger.pdf",
    )
    mock_bot.quit.assert_called_once()
