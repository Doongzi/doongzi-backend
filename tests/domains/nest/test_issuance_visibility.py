"""둥지 응답의 발급 파일 사용자 노출 규칙 테스트."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.domains.nest.service import _build_issuance_map_for_nests, _to_nest_data
from app.models.enums import (
    ContractTypeEnum,
    DocumentTypeEnum,
    PropertyTypeEnum,
    TaskStatusEnum,
)


class _FakeResult:
    def __init__(self, rows: list[SimpleNamespace]) -> None:
        self._rows = rows

    def all(self) -> list[SimpleNamespace]:
        return self._rows


class _FakeDb:
    def __init__(self, execute_rows: list[list[SimpleNamespace]]) -> None:
        self._execute_rows = list(execute_rows)
        self.statements = []

    async def execute(self, statement):
        self.statements.append(statement)
        return _FakeResult(self._execute_rows.pop(0))

    async def get(self, _model, _id):
        return SimpleNamespace(s3_url="issuance/ledger/test.pdf")


def _fake_nest(nest_id: uuid.UUID):
    return SimpleNamespace(
        id=nest_id,
        user_id=uuid.uuid4(),
        type_id=1,
        property_type=SimpleNamespace(code=PropertyTypeEnum.APARTMENT),
        contract_type=ContractTypeEnum.JEONSE,
        address_road="서울특별시 강남구 테스트로 1",
        address_detail="101동 201호",
        name="visibility nest",
        deposit=300000000,
        rent=0,
        exclusive_area=None,
        is_violation_building=None,
        memo=None,
        created_at=datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
        updated_at=None,
        clauses=None,
    )


@pytest.mark.asyncio
async def test_hidden_auto_ledger_success_is_excluded_from_nest_file_badge() -> None:
    """hidden AUTO SUCCESS 건축물대장은 둥지 파일 뱃지에서 제외합니다."""
    nest_id = uuid.uuid4()
    db = _FakeDb(execute_rows=[[], []])

    issuance_map = await _build_issuance_map_for_nests(
        db,
        [nest_id],
        include_file_url=True,
    )
    nest_data = _to_nest_data(
        _fake_nest(nest_id),
        issuance_map.get(nest_id),
        include_file_url=True,
    )

    assert nest_data.latest_ledger_status is None
    assert nest_data.has_ledger_file is False
    assert nest_data.latest_ledger_file_url is None


@pytest.mark.asyncio
async def test_visible_ledger_success_is_included_in_nest_file_badge() -> None:
    """visible SUCCESS 건축물대장은 둥지 파일 뱃지와 파일 URL에 포함합니다."""
    nest_id = uuid.uuid4()
    task_id = uuid.uuid4()
    file_id = uuid.uuid4()
    db = _FakeDb(
        execute_rows=[
            [
                SimpleNamespace(
                    id=task_id,
                    nest_id=nest_id,
                    document_type=DocumentTypeEnum.LEDGER,
                    status=TaskStatusEnum.SUCCESS,
                )
            ],
            [
                SimpleNamespace(
                    nest_id=nest_id,
                    document_type=DocumentTypeEnum.LEDGER,
                    file_id=file_id,
                )
            ],
        ]
    )

    with patch(
        "app.domains.nest.service.generate_presigned_url",
        return_value="https://example.com/ledger.pdf",
    ):
        issuance_map = await _build_issuance_map_for_nests(
            db,
            [nest_id],
            include_file_url=True,
        )

    nest_data = _to_nest_data(
        _fake_nest(nest_id),
        issuance_map.get(nest_id),
        include_file_url=True,
    )

    assert nest_data.latest_ledger_status == TaskStatusEnum.SUCCESS
    assert nest_data.latest_ledger_task_id == task_id
    assert nest_data.has_ledger_file is True
    assert nest_data.latest_ledger_file_url == "https://example.com/ledger.pdf"


@pytest.mark.asyncio
async def test_issuance_map_queries_only_visible_tasks() -> None:
    """둥지 발급 요약 쿼리는 사용자 노출 task만 조회합니다."""
    db = _FakeDb(execute_rows=[[], []])

    await _build_issuance_map_for_nests(
        db,
        [uuid.uuid4()],
        include_file_url=False,
    )

    assert len(db.statements) == 2
    sql_texts = [str(statement) for statement in db.statements]
    assert all("visible_to_user_at IS NOT NULL" in sql for sql in sql_texts)
