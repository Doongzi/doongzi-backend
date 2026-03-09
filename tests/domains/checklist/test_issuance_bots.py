import os
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.domains.checklist.utils.automatic_issuance.registry_issuance import (
    PaymentHandler,
    SimpleIrosBot,
)
from app.domains.checklist.utils.building_ledger.building_ledger_issuance import (
    BuildingLedgerBot,
)


def _debug_output_root() -> str:
    return os.path.join(tempfile.gettempdir(), "doongzi_debug_outputs")


def test_simple_iros_bot_uses_temp_debug_output_dir() -> None:
    with (
        patch(
            "app.domains.checklist.utils.automatic_issuance.registry_issuance.webdriver.Chrome",
            return_value=MagicMock(),
        ),
        patch(
            "app.domains.checklist.utils.automatic_issuance.registry_issuance.ChromeDriverManager.install",
            return_value="/tmp/chromedriver",
        ),
        patch(
            "app.domains.checklist.utils.automatic_issuance.registry_issuance.shutil.copy"
        ),
    ):
        bot = SimpleIrosBot(headless=True, download_dir=tempfile.gettempdir())

    try:
        assert bot.session_dir.startswith(_debug_output_root())
    finally:
        bot.quit()


def test_building_ledger_bot_uses_temp_debug_output_dir() -> None:
    with (
        patch(
            "app.domains.checklist.utils.building_ledger.building_ledger_issuance.webdriver.Chrome",
            return_value=MagicMock(),
        ),
        patch(
            "app.domains.checklist.utils.building_ledger.building_ledger_issuance.ChromeDriverManager.install",
            return_value="/tmp/chromedriver",
        ),
        patch(
            "app.domains.checklist.utils.building_ledger.building_ledger_issuance.shutil.copy"
        ),
    ):
        bot = BuildingLedgerBot(headless=True, pdf_dir=tempfile.gettempdir())

    try:
        assert bot.session_dir.startswith(_debug_output_root())
    finally:
        bot.quit()


def test_payment_handler_process_issue_fails_when_pdf_is_not_downloaded() -> None:
    run_step_calls: list[tuple[int, object, str]] = []

    def run_step(
        step_num: int,
        step_name: str,
        action_fn,
        verify_fn=None,
        verify_msg: str = "",
    ) -> bool:
        run_step_calls.append((step_num, verify_fn, verify_msg))
        if step_num < 20:
            return True

        action_fn()
        return verify_fn() if verify_fn is not None else True

    bot = SimpleNamespace(
        driver=MagicMock(),
        wait=MagicMock(),
        logger=MagicMock(),
        run_step=MagicMock(side_effect=run_step),
        verify_checkbox_selected=MagicMock(return_value=True),
        click_by_id=MagicMock(),
        smart_click=MagicMock(),
        find_visible=MagicMock(return_value=None),
        SLEEP_PAGE_LOAD=0,
        SLEEP_CLICK=0,
        SLEEP_POPUP=0,
        download_dir=tempfile.gettempdir(),
        timestamp="20260309_010203",
        pdf_path="/tmp/stale.pdf",
    )
    handler = PaymentHandler(bot)

    with patch(
        "app.domains.checklist.utils.automatic_issuance.registry_issuance.time.sleep"
    ):
        assert handler.process_issue() is False

    assert len(run_step_calls) == 3
    assert run_step_calls[2][0] == 20
    assert run_step_calls[2][1] is not None
    assert run_step_calls[2][2]
    assert bot.pdf_path is None
