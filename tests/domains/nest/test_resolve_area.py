"""resolve_nest_exclusive_area / _run_area_pipeline 단위 테스트.

전유공용면적 재조회 엔드포인트(`POST /nests/{id}/resolve-area`) 의 서비스 레이어를
직접 검증한다. JUSO 재조회 (`NestJusoAddressValidator.search_road_address`) 와
건축물대장 파이프라인(`_run_area_pipeline`) 을 mock 하여 분기 로직만 격리한다.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from app.core.exceptions import InternalServerErrorException
from app.domains.nest.exceptions import (
    NestAddressValidationException,
    NestDuplicateAddressException,
    NestNotFoundException,
    NestPermissionException,
)
from app.domains.nest.schemas import NestResolveAreaRequest
from app.domains.nest.service import _run_area_pipeline, resolve_nest_exclusive_area
from app.domains.nest.utils.address_validation import (
    ResolvedRoadAddress,
    ValidatedNestAddress,
)
from app.domains.nest.utils.building_ledger import (
    ExclusiveAreaResult,
    LedgerAddressParams,
    PropertyTypeResolutionResult,
)
from app.models.enums import PropertyTypeEnum

NOW = datetime(2026, 4, 17, 12, 0, 0, tzinfo=timezone.utc)
ROAD_ADDR = "서울특별시 도봉구 마들로 696"


class _FakeNest:
    def __init__(
        self,
        user_id: uuid.UUID,
        nest_id: uuid.UUID | None = None,
        address_detail: str | None = "101호",
        exclusive_area: float | None = None,
    ) -> None:
        self.id = nest_id or uuid.uuid4()
        self.user_id = user_id
        self.address_road = ROAD_ADDR
        self.address_detail = address_detail
        self.exclusive_area = exclusive_area
        self.created_at = NOW


def _mock_db(nest: _FakeNest | None, *extra_scalars: object) -> AsyncMock:
    """execute 모킹. 기본은 nest SELECT 1회. extra_scalars 를 넘기면 그만큼
    후속 execute 가 추가 mock 결과를 반환 (예: 중복 주소 검사 SELECT).
    """
    mock_db = AsyncMock()
    if not extra_scalars:
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = nest
        mock_db.execute.return_value = mock_result
        return mock_db

    result_mocks = []
    for value in (nest, *extra_scalars):
        r = MagicMock()
        r.scalar_one_or_none.return_value = value
        result_mocks.append(r)
    mock_db.execute.side_effect = result_mocks
    return mock_db


def _resolved_road_address() -> ResolvedRoadAddress:
    return ResolvedRoadAddress(
        road_address=ROAD_ADDR,
        jibun_address="서울특별시 도봉구 방학동 720-33",
        zonecode="01327",
        adm_cd="1168010500",
        rn_mgt_sn="116803122010",
        udrt_yn="0",
        buld_mnnm="696",
        buld_slno="0",
        lnbr_mnnm="720",
        lnbr_slno="33",
        mt_yn="0",
        bd_mgt_sn="1168010500101430040016984",
        building_name="",
    )


def _apt_resolution(
    corrected: LedgerAddressParams | None = None,
) -> PropertyTypeResolutionResult:
    return PropertyTypeResolutionResult(
        property_type=PropertyTypeEnum.APARTMENT,
        reason=None,
        candidates=[PropertyTypeEnum.APARTMENT],
        corrected_address_params=corrected,
    )


def _cat4_resolution() -> PropertyTypeResolutionResult:
    return PropertyTypeResolutionResult(
        property_type=None,
        reason="LEDGER_LOOKUP_NO_RESULT",
        candidates=[],
    )


def _validated_address(
    dong: str | None = None,
    ho: str | None = "101",
    floor: str | None = None,
) -> ValidatedNestAddress:
    return ValidatedNestAddress(
        road_address=ROAD_ADDR,
        jibun_address=None,
        zonecode="01327",
        building_name=None,
        address_detail="101호",
        full_address=f"{ROAD_ADDR} 101호",
        detail_validated=True,
        dong=dong,
        floor=floor,
        ho=ho,
        adm_cd="1168010500",
        rn_mgt_sn="116803122010",
        udrt_yn="0",
        buld_mnnm="696",
        buld_slno="0",
        lnbr_mnnm="720",
        lnbr_slno="33",
        mt_yn="0",
        bd_mgt_sn=None,
    )


# ---------------------------------------------------------------------------
# 성공/후보 분기
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resolve_returns_area_when_single_match() -> None:
    """건축물대장 단일 매칭 → area 반환, nest.exclusive_area 갱신."""
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="101호")
    mock_db = _mock_db(nest)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(return_value=_resolved_road_address()),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(
                return_value=(
                    _apt_resolution(),
                    ExclusiveAreaResult(area=28.2, dong_candidates=[]),
                )
            ),
        ),
    ):
        result = await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong=None,
        )

    assert result.exclusive_area == 28.2
    assert result.dong_candidates == []
    assert nest.exclusive_area == 28.2
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_resolve_returns_candidates_when_multi_match() -> None:
    """복수 동 ambiguity → area=None, candidates 반환, nest 는 미변경."""
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="101호")
    mock_db = _mock_db(nest)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(return_value=_resolved_road_address()),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(
                return_value=(
                    _apt_resolution(),
                    ExclusiveAreaResult(area=None, dong_candidates=["가동", "나동"]),
                )
            ),
        ),
    ):
        result = await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong=None,
        )

    assert result.exclusive_area is None
    assert result.dong_candidates == ["가동", "나동"]
    assert nest.exclusive_area is None
    mock_db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_resolve_with_hint_returns_area() -> None:
    """picker 선택 dong 힌트로 재호출 시 매칭 성공."""
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="101호")
    # None = 중복 주소 없음 (덮어쓰기 직전 _assert_no_duplicate_address 통과)
    mock_db = _mock_db(nest, None)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(return_value=_resolved_road_address()),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(
                return_value=(
                    _apt_resolution(),
                    ExclusiveAreaResult(area=28.2, dong_candidates=[]),
                )
            ),
        ),
    ):
        result = await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong="가동",
        )

    assert result.exclusive_area == 28.2
    assert nest.exclusive_area == 28.2


@pytest.mark.asyncio
async def test_resolve_with_hint_still_unresolvable() -> None:
    """힌트를 줘도 매칭 실패 → area=None, candidates=[], nest 미변경."""
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="101호")
    mock_db = _mock_db(nest)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(return_value=_resolved_road_address()),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(
                return_value=(
                    _apt_resolution(),
                    ExclusiveAreaResult(area=None, dong_candidates=[]),
                )
            ),
        ),
    ):
        result = await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong="가동",
        )

    assert result.exclusive_area is None
    assert result.dong_candidates == []
    assert nest.exclusive_area is None
    mock_db.commit.assert_not_awaited()


# ---------------------------------------------------------------------------
# address_detail 갱신 분기
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resolve_updates_address_detail_when_dong_selected() -> None:
    """selected_dong + 매칭 성공 시 nest.address_detail 이 갱신된다.

    selected_dong 은 _match_exclusive_use_items 원본 dongNm ("가동") 이므로
    그대로 사용하고 "동" 접미사를 재부착하지 않는다.
    """
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="2층 101호")
    # None = 중복 주소 없음 (덮어쓰기 직전 _assert_no_duplicate_address 통과)
    mock_db = _mock_db(nest, None)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(return_value=_resolved_road_address()),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(
                return_value=(
                    _apt_resolution(),
                    ExclusiveAreaResult(area=28.2, dong_candidates=[]),
                )
            ),
        ),
    ):
        await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong="가동",
        )

    assert nest.address_detail == "가동 2층 101호"


@pytest.mark.asyncio
async def test_resolve_preserves_address_detail_when_no_dong_selected() -> None:
    """selected_dong=None + matched_dong 미식별 → address_detail 원본 보존."""
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="2층 101호")
    mock_db = _mock_db(nest)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(return_value=_resolved_road_address()),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(
                return_value=(
                    _apt_resolution(),
                    ExclusiveAreaResult(area=28.2, dong_candidates=[]),
                )
            ),
        ),
    ):
        await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong=None,
        )

    assert nest.address_detail == "2층 101호"


@pytest.mark.asyncio
async def test_resolve_applies_matched_dong_when_user_omitted_dong() -> None:
    """사용자가 동 미입력 + ledger 단일 매칭으로 동 식별 시 address_detail 자동 반영.

    후속 IROS 발급이 동일한 동 정보를 사용하도록 보장하기 위함.
    """
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="2층 101호")
    # None = 중복 주소 없음 (덮어쓰기 직전 _assert_no_duplicate_address 통과)
    mock_db = _mock_db(nest, None)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(return_value=_resolved_road_address()),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(
                return_value=(
                    _apt_resolution(),
                    ExclusiveAreaResult(
                        area=28.2, dong_candidates=[], matched_dong="가동"
                    ),
                )
            ),
        ),
    ):
        result = await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong=None,
        )

    assert nest.address_detail == "가동 2층 101호"
    assert result.matched_dong == "가동"


@pytest.mark.asyncio
async def test_resolve_raises_when_new_detail_collides_with_existing_nest() -> None:
    """picker 선택으로 재구성한 detail 이 동일 유저의 다른 활성 둥지와 충돌하면 409.

    시나리오: Nest A "가동 101호" 가 이미 존재하는 상태에서, Nest B "101호" 의
    resolve-area 가 selected_dong="가동" 으로 호출되어 B 의 detail 이 "가동 101호"
    로 재구성되는 경우. create_nest 의 (user_id, address_road, address_detail)
    유일성 불변식을 뚫지 않도록 덮어쓰기 전에 차단되어야 한다.
    """
    user_id = uuid.uuid4()
    nest_b = _FakeNest(user_id=user_id, address_detail="101호")
    colliding_nest_id = uuid.uuid4()
    # 두 번째 execute 결과 = Nest A 의 id (중복 발견 → 예외)
    mock_db = _mock_db(nest_b, colliding_nest_id)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(return_value=_resolved_road_address()),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(
                return_value=(
                    _apt_resolution(),
                    ExclusiveAreaResult(area=28.2, dong_candidates=[]),
                )
            ),
        ),
    ):
        with pytest.raises(NestDuplicateAddressException):
            await resolve_nest_exclusive_area(
                db=mock_db,
                nest_id=nest_b.id,
                user_id=user_id,
                selected_dong="가동",
            )

    # 덮어쓰기는 예외 전에 차단 — detail/area 모두 원본 보존, commit 금지
    assert nest_b.address_detail == "101호"
    assert nest_b.exclusive_area is None
    mock_db.commit.assert_not_awaited()


# ---------------------------------------------------------------------------
# 조기 반환 / 실패 분기
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resolve_without_ho_in_address_detail() -> None:
    """address_detail 에 ho 가 없으면 API 호출 없이 빈 결과."""
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="2층")
    mock_db = _mock_db(nest)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(),
        ) as mock_search,
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(),
        ) as mock_pipeline,
    ):
        result = await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong=None,
        )

    assert result.exclusive_area is None
    assert result.dong_candidates == []
    mock_search.assert_not_awaited()
    mock_pipeline.assert_not_awaited()


@pytest.mark.asyncio
async def test_resolve_cat4_returns_empty_both() -> None:
    """건축물대장 미등록(CAT4) → area=None, candidates=[]."""
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="101호")
    mock_db = _mock_db(nest)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(return_value=_resolved_road_address()),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(
                return_value=(
                    _cat4_resolution(),
                    ExclusiveAreaResult(area=None, dong_candidates=[]),
                )
            ),
        ),
    ):
        result = await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong=None,
        )

    assert result.exclusive_area is None
    assert result.dong_candidates == []


@pytest.mark.asyncio
async def test_resolve_juso_no_result_returns_empty() -> None:
    """JUSO 재조회 0건 (NestAddressValidationException) → 빈 결과."""
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="101호")
    mock_db = _mock_db(nest)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(
                side_effect=NestAddressValidationException("no result"),
            ),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(),
        ) as mock_pipeline,
    ):
        result = await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong=None,
        )

    assert result.exclusive_area is None
    assert result.dong_candidates == []
    mock_pipeline.assert_not_awaited()


@pytest.mark.asyncio
async def test_resolve_juso_failure_returns_empty() -> None:
    """JUSO 재조회 500 (InternalServerErrorException) → 빈 결과로 downgrade."""
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="101호")
    mock_db = _mock_db(nest)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(
                side_effect=InternalServerErrorException("juso down"),
            ),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(),
        ) as mock_pipeline,
    ):
        result = await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong=None,
        )

    assert result.exclusive_area is None
    assert result.dong_candidates == []
    mock_pipeline.assert_not_awaited()


# ---------------------------------------------------------------------------
# 권한/존재 분기
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resolve_nonexistent_nest() -> None:
    """존재하지 않는 nest_id → 404."""
    mock_db = _mock_db(None)

    with pytest.raises(NestNotFoundException):
        await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            selected_dong=None,
        )


@pytest.mark.asyncio
async def test_resolve_unauthorized_nest() -> None:
    """타 사용자 nest → 403."""
    owner_id = uuid.uuid4()
    other_id = uuid.uuid4()
    nest = _FakeNest(user_id=owner_id)
    mock_db = _mock_db(nest)

    with pytest.raises(NestPermissionException):
        await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=other_id,
            selected_dong=None,
        )


# ---------------------------------------------------------------------------
# _run_area_pipeline 단독 검증 (fallback corrected_params 전달 경로)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pipeline_uses_corrected_params_when_fallback() -> None:
    """resolve_property_type_from_validated_address 가 corrected_params 를 돌려주면
    fetch_exclusive_area 가 그 params 를 받는다. 없으면 build_ledger_address_params 로 fallback.
    """
    corrected = LedgerAddressParams(
        b_code="1168010500",
        main_address_no="0721",  # ji+10 보정
        sub_address_no="0033",
        mountain_yn="0",
        road_address=ROAD_ADDR,
    )

    validated = _validated_address(dong=None, ho="101")

    with (
        patch(
            "app.domains.nest.service.resolve_property_type_from_validated_address",
            new=AsyncMock(return_value=_apt_resolution(corrected=corrected)),
        ),
        patch(
            "app.domains.nest.service.fetch_exclusive_area",
            new=AsyncMock(
                return_value=ExclusiveAreaResult(area=28.2, dong_candidates=[]),
            ),
        ) as mock_fetch,
    ):
        _, exclusive_result = await _run_area_pipeline(
            validated_address=validated,
            http_client=MagicMock(),
            service_key="test-key",
        )

    assert exclusive_result.area == 28.2
    mock_fetch.assert_awaited_once()
    kwargs = mock_fetch.await_args.kwargs
    assert kwargs["address_params"] is corrected


@pytest.mark.asyncio
async def test_pipeline_uses_original_params_when_no_correction() -> None:
    """corrected_params 가 None 이면 build_ledger_address_params(validated_address) 사용."""
    validated = _validated_address(dong=None, ho="101")

    with (
        patch(
            "app.domains.nest.service.resolve_property_type_from_validated_address",
            new=AsyncMock(return_value=_apt_resolution(corrected=None)),
        ),
        patch(
            "app.domains.nest.service.fetch_exclusive_area",
            new=AsyncMock(
                return_value=ExclusiveAreaResult(area=None, dong_candidates=[]),
            ),
        ) as mock_fetch,
    ):
        await _run_area_pipeline(
            validated_address=validated,
            http_client=MagicMock(),
            service_key="test-key",
        )

    kwargs = mock_fetch.await_args.kwargs
    address_params = kwargs["address_params"]
    assert address_params.b_code == "1168010500"
    assert address_params.main_address_no == "720"
    assert address_params.sub_address_no == "33"


# ---------------------------------------------------------------------------
# race condition (lost update) 방지
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resolve_skips_overwrite_when_exclusive_area_already_set() -> None:
    """외부 API 대기 동안 다른 경로로 nest.exclusive_area 가 채워졌을 때,
    refresh 이후 가드가 발동해 덮어쓰기 없이 기존 값을 반환한다 (lost update 방지).
    """
    user_id = uuid.uuid4()
    nest = _FakeNest(user_id=user_id, address_detail="101호")
    mock_db = _mock_db(nest)

    async def _refresh_side_effect(obj, attribute_names=None) -> None:  # noqa: ANN001
        # 다른 탭 / 수동 PATCH 로 이미 채워진 상태를 시뮬레이션
        obj.exclusive_area = 30.5

    mock_db.refresh = AsyncMock(side_effect=_refresh_side_effect)

    with (
        patch(
            "app.domains.nest.service.NestJusoAddressValidator.search_road_address",
            new=AsyncMock(return_value=_resolved_road_address()),
        ),
        patch(
            "app.domains.nest.service._run_area_pipeline",
            new=AsyncMock(
                return_value=(
                    _apt_resolution(),
                    ExclusiveAreaResult(area=28.2, dong_candidates=[]),
                )
            ),
        ),
    ):
        result = await resolve_nest_exclusive_area(
            db=mock_db,
            nest_id=nest.id,
            user_id=user_id,
            selected_dong=None,
        )

    assert result.exclusive_area == 30.5
    assert result.dong_candidates == []
    assert nest.exclusive_area == 30.5
    mock_db.commit.assert_not_awaited()


# ---------------------------------------------------------------------------
# NestResolveAreaRequest 스키마 유효성 검증
# ---------------------------------------------------------------------------


class TestNestResolveAreaRequest:
    """selected_dong 길이 상한. address_detail(VARCHAR(255)) 에 연결되므로
    422 (pydantic) 가 commit 시점 500 (StringDataRightTruncation) 을 막는다.
    """

    def test_accepts_selected_dong_within_limit(self) -> None:
        req = NestResolveAreaRequest(selectedDong="가동")
        assert req.selected_dong == "가동"

    def test_accepts_none(self) -> None:
        req = NestResolveAreaRequest()
        assert req.selected_dong is None

    def test_rejects_selected_dong_exceeding_max_length(self) -> None:
        with pytest.raises(ValidationError) as exc_info:
            NestResolveAreaRequest(selectedDong="A" * 101)
        errors = exc_info.value.errors()
        assert any(e["type"] == "string_too_long" for e in errors)
