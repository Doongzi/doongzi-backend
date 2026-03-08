import uuid
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock, MagicMock, patch

from app.domains.checklist.tasks import issue_ledger_task, issue_registry_task
from app.domains.checklist.utils.automatic_issuance.registry_issuance import (
    DuplicatePaymentError,
)
from app.models.enums import DocumentTypeEnum, IssuanceErrorCodeEnum


def test_issue_registry_task_success_flow() -> None:
    issuance_task_id = str(uuid.uuid4())
    nest_id = uuid.uuid4()
    mocked_task = SimpleNamespace(nest_id=nest_id)
    mock_bot = MagicMock()
    mock_bot.run.return_value = "C:\\temp\\registry.pdf"
    mock_bot.timestamp = "20260309_010203"

    with (
        patch(
            "app.domains.checklist.tasks._set_task_processing",
            new=AsyncMock(return_value="서울특별시 금천구 디지털로12길 15"),
        ),
        patch(
            "app.domains.checklist.tasks._get_issuance_task",
            new=AsyncMock(return_value=mocked_task),
        ),
        patch(
            "app.domains.checklist.tasks._save_success",
            new=AsyncMock(),
        ) as mock_save_success,
        patch("app.core.s3.upload_file") as mock_upload,
        patch(
            "app.core.s3.build_s3_key",
            return_value="issuance/test/registry.pdf",
        ) as mock_build_key,
        patch(
            "app.domains.checklist.utils.automatic_issuance.registry_issuance.SimpleIrosBot",
            return_value=mock_bot,
        ) as mock_bot_cls,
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
        str(nest_id),
        "registry",
        "20260309_010203",
    )
    mock_save_success.assert_awaited_once_with(
        issuance_task_id,
        nest_id,
        DocumentTypeEnum.REGISTRY,
        "issuance/test/registry.pdf",
    )
    mock_bot.quit.assert_called_once()


def test_issue_registry_task_handles_duplicate_payment() -> None:
    issuance_task_id = str(uuid.uuid4())
    nest_id = uuid.uuid4()
    mocked_task = SimpleNamespace(nest_id=nest_id)
    mock_bot = MagicMock()
    mock_bot.run.side_effect = DuplicatePaymentError()

    with (
        patch(
            "app.domains.checklist.tasks._set_task_processing",
            new=AsyncMock(return_value="서울특별시 금천구 디지털로12길 15"),
        ),
        patch(
            "app.domains.checklist.tasks._get_issuance_task",
            new=AsyncMock(return_value=mocked_task),
        ),
        patch(
            "app.domains.checklist.tasks._save_failure",
            new=AsyncMock(),
        ) as mock_save_failure,
        patch(
            "app.domains.checklist.utils.automatic_issuance.registry_issuance.SimpleIrosBot",
            return_value=mock_bot,
        ),
    ):
        issue_registry_task.run(issuance_task_id)

    mock_save_failure.assert_awaited_once_with(
        issuance_task_id,
        IssuanceErrorCodeEnum.DUPLICATE_PAYMENT,
    )
    mock_bot.quit.assert_called_once()


def test_issue_registry_task_marks_unknown_when_pdf_missing() -> None:
    issuance_task_id = str(uuid.uuid4())
    nest_id = uuid.uuid4()
    mocked_task = SimpleNamespace(nest_id=nest_id)
    mock_bot = MagicMock()
    mock_bot.run.return_value = None

    with (
        patch(
            "app.domains.checklist.tasks._set_task_processing",
            new=AsyncMock(return_value="서울특별시 금천구 디지털로12길 15"),
        ),
        patch(
            "app.domains.checklist.tasks._get_issuance_task",
            new=AsyncMock(return_value=mocked_task),
        ),
        patch(
            "app.domains.checklist.tasks._save_failure",
            new=AsyncMock(),
        ) as mock_save_failure,
        patch(
            "app.domains.checklist.utils.automatic_issuance.registry_issuance.SimpleIrosBot",
            return_value=mock_bot,
        ),
    ):
        issue_registry_task.run(issuance_task_id)

    mock_save_failure.assert_awaited_once_with(
        issuance_task_id,
        IssuanceErrorCodeEnum.UNKNOWN,
    )
    mock_bot.quit.assert_called_once()


def test_issue_ledger_task_success_flow() -> None:
    issuance_task_id = str(uuid.uuid4())
    nest_id = uuid.uuid4()
    mocked_task = SimpleNamespace(nest_id=nest_id)
    mock_bot = MagicMock()
    mock_bot.run.return_value = "C:\\temp\\ledger.pdf"
    mock_bot.timestamp = "20260309_010203"

    with (
        patch(
            "app.domains.checklist.tasks._set_task_processing",
            new=AsyncMock(return_value="서울특별시 금천구 디지털로12길 15"),
        ),
        patch(
            "app.domains.checklist.tasks._get_issuance_task",
            new=AsyncMock(return_value=mocked_task),
        ),
        patch(
            "app.domains.checklist.tasks._save_success",
            new=AsyncMock(),
        ) as mock_save_success,
        patch("app.core.s3.upload_file") as mock_upload,
        patch(
            "app.core.s3.build_s3_key",
            return_value="issuance/test/ledger.pdf",
        ) as mock_build_key,
        patch(
            "app.domains.checklist.utils.building_ledger.building_ledger_issuance.BuildingLedgerBot",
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
        str(nest_id),
        "ledger",
        "20260309_010203",
    )
    mock_save_success.assert_awaited_once_with(
        issuance_task_id,
        nest_id,
        DocumentTypeEnum.LEDGER,
        "issuance/test/ledger.pdf",
    )
    mock_bot.quit.assert_called_once()
