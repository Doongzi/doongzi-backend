import logging
import uuid
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.exceptions import InternalServerErrorException
from app.core.s3 import generate_presigned_url
from app.domains.clause.policy import normalize_clause_texts
from app.domains.clause.schemas import ClauseAnalysisData
from app.domains.clause.service import (
    get_latest_clause_tasks_by_input,
    sync_contract_analyze_status,
)
from app.domains.nest.exceptions import (
    NestAddressValidationException,
    NestChecklistAlreadyInitializedException,
    NestDuplicateAddressException,
    NestNotFoundException,
    NestPermissionException,
    PropertyTypeNotFoundException,
)
from app.domains.nest.schemas import (
    NestAddressValidationData,
    NestAddressValidationRequest,
    NestCreateRequest,
    NestData,
    NestResolveAreaResponse,
    NestUpdateRequest,
    ClauseLatestResultData,
)
from app.domains.nest.utils import (
    NestJusoAddressValidator,
    ValidatedNestAddress,
    parse_detail_address,
)
from app.domains.nest.utils.building_ledger import (
    ExclusiveAreaResult,
    PropertyTypeResolutionResult,
    build_ledger_address_params,
    fetch_exclusive_area,
    resolve_property_type_from_validated_address,
)
from app.domains.checklist.factory import NestContext, build_checklist_keys
from app.domains.checklist.factory.pipeline import PREREQUISITE_MAP
from app.models.analysis import File
from app.models.checklist import ChecklistStatus
from app.models.enums import (
    ChecklistStatusEnum,
    DocumentTypeEnum,
    FileRoleEnum,
    PropertyTypeEnum,
    TaskStatusEnum,
)
from app.models.issuance import IssuanceTask
from app.models.nest import Nest, PropertyType

logger = logging.getLogger("nest.service")


def _to_nest_address_validation_data(
    *,
    validated_address: ValidatedNestAddress,
    resolution_result: PropertyTypeResolutionResult,
    exclusive_area: float | None = None,
    dong_candidates: list[str] | None = None,
    matched_dong: str | None = None,
) -> NestAddressValidationData:
    return NestAddressValidationData(
        road_address=validated_address.road_address,
        jibun_address=validated_address.jibun_address,
        zonecode=validated_address.zonecode,
        building_name=validated_address.building_name,
        address_detail=validated_address.address_detail,
        full_address=validated_address.full_address,
        detail_validated=validated_address.detail_validated,
        dong=validated_address.dong,
        floor=validated_address.floor,
        ho=validated_address.ho,
        adm_cd=validated_address.adm_cd,
        rn_mgt_sn=validated_address.rn_mgt_sn,
        udrt_yn=validated_address.udrt_yn,
        buld_mnnm=validated_address.buld_mnnm,
        buld_slno=validated_address.buld_slno,
        bd_mgt_sn=validated_address.bd_mgt_sn,
        property_type=resolution_result.property_type,
        property_type_reason=resolution_result.reason,
        property_type_candidates=resolution_result.candidates,
        exclusive_area=exclusive_area,
        dong_candidates=dong_candidates or [],
        matched_dong=matched_dong,
    )


async def _run_area_pipeline(
    validated_address: ValidatedNestAddress,
    http_client: httpx.AsyncClient,
    service_key: str,
) -> tuple[PropertyTypeResolutionResult, ExclusiveAreaResult]:
    """
    주택유형 판정 → corrected_params 있으면 그걸로, 없으면 원본 params로 전용면적 조회.
    validate_nest_address 와 resolve_nest_exclusive_area 두 진입점이 공유한다.
    """
    resolution_result = await resolve_property_type_from_validated_address(
        validated_address=validated_address,
        http_client=http_client,
        service_key=service_key,
    )
    address_params = (
        resolution_result.corrected_address_params
        or build_ledger_address_params(validated_address)
    )
    exclusive_result = await fetch_exclusive_area(
        address_params=address_params,
        http_client=http_client,
        service_key=service_key,
        dong_nm=validated_address.dong,
        ho_nm=validated_address.ho,
    )
    return resolution_result, exclusive_result


async def validate_nest_address(
    payload: NestAddressValidationRequest,
    http_client: httpx.AsyncClient | None = None,
) -> NestAddressValidationData:
    """
    Input:
        payload (NestAddressValidationRequest): 다음 우편번호 팝업 선택 주소 및 상세 주소
        http_client (httpx.AsyncClient | None): 외부 주입용 HTTP 클라이언트 (테스트 시 사용)

    Output:
        NestAddressValidationData: 행정안전부 검증 완료된 주소 데이터

    Exception:
        NestAddressValidationException(400): 선택한 주소가 행정안전부 검색 결과와 불일치할 경우
        NestAddressDetailValidationException(400): 상세 주소(동/층/호)가 검증 결과에 없을 경우
        InternalServerErrorException(500): 행정안전부 API 호출 실패 시

    Description:
        행정안전부 도로명주소 API를 통해 선택된 주소를 검증하고,
        상세 주소(동/층/호)를 정규화한 뒤 건축물대장 층별개요 기반으로
        property_type 자동 판정을 시도하여 반환합니다.
    """
    settings = get_settings()

    owns_client = http_client is None
    if owns_client:
        http_client = httpx.AsyncClient()

    try:
        validator = NestJusoAddressValidator(
            http_client=http_client,
            search_api_key=settings.JUSO_API_KEY,
            detail_api_key=settings.JUSO_DETAIL_API_KEY,
        )
        validated_address = await validator.validate(
            selected_address=payload.selected_address,
            address_detail=payload.address_detail,
        )
        resolution_result, exclusive_result = await _run_area_pipeline(
            validated_address=validated_address,
            http_client=http_client,
            service_key=settings.BUILDING_REGISTER_SERVICE_KEY,
        )
        return _to_nest_address_validation_data(
            validated_address=validated_address,
            resolution_result=resolution_result,
            exclusive_area=exclusive_result.area,
            dong_candidates=exclusive_result.dong_candidates,
            matched_dong=exclusive_result.matched_dong,
        )
    finally:
        if owns_client:
            await http_client.aclose()


async def resolve_nest_exclusive_area(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    selected_dong: str | None,
    http_client: httpx.AsyncClient | None = None,
) -> NestResolveAreaResponse:
    """
    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 대상 둥지 ID
        user_id (uuid.UUID): 요청 사용자 ID (소유권 검증용)
        selected_dong (str | None): picker 에서 선택한 dongNm 원본값 (최초 호출은 None)
        http_client (httpx.AsyncClient | None): 외부 주입용 HTTP 클라이언트

    Output:
        NestResolveAreaResponse: 전용면적 (확정 시) + dong_candidates (ambiguity 시)

    Exception:
        NestNotFoundException(404): 둥지가 존재하지 않음
        NestPermissionException(403): 소유권 없음

    Description:
        상세 페이지에서 "전용면적 확인하기" 버튼으로 호출. nest.address_road 로 JUSO
        재조회 → ValidatedNestAddress 재구성 → _run_area_pipeline 실행.
        - selected_dong 은 면적 계산 힌트 (_match_exclusive_use_items 의 dong 필터용)
        - 면적 확정 시 nest.exclusive_area 갱신
        - selected_dong 이 주어진 확정 케이스는 nest.address_detail 도 "{selected_dong} [{floor}층] {ho}호" 로 갱신 (후속 IROS 발급이 동일 동 정보 사용)
        - JUSO 재조회가 no-result 또는 일시 장애면 empty response 로 downgrade
          (사용자는 수동 입력 경로로 우회).
    """
    settings = get_settings()
    owns_client = http_client is None
    if owns_client:
        http_client = httpx.AsyncClient()

    try:
        result = await db.execute(select(Nest).where(Nest.id == nest_id))
        nest = result.scalar_one_or_none()
        if not nest:
            raise NestNotFoundException()
        if nest.user_id != user_id:
            raise NestPermissionException()

        parsed = parse_detail_address(nest.address_detail or "")
        if not parsed.ho:
            return NestResolveAreaResponse(
                exclusive_area=None, dong_candidates=[], matched_dong=None
            )

        validator = NestJusoAddressValidator(
            http_client=http_client,
            search_api_key=settings.JUSO_API_KEY,
            detail_api_key=settings.JUSO_DETAIL_API_KEY,
        )
        try:
            resolved = await validator.search_road_address(nest.address_road)
        except NestAddressValidationException:
            logger.warning(
                "resolve-area JUSO lookup returned no result: nest_id=%s, address_road=%s",
                nest.id,
                nest.address_road,
            )
            return NestResolveAreaResponse(
                exclusive_area=None, dong_candidates=[], matched_dong=None
            )
        except InternalServerErrorException:
            logger.exception(
                "resolve-area JUSO lookup failed: nest_id=%s, address_road=%s",
                nest.id,
                nest.address_road,
            )
            return NestResolveAreaResponse(
                exclusive_area=None, dong_candidates=[], matched_dong=None
            )

        validated = ValidatedNestAddress(
            road_address=resolved.road_address,
            jibun_address=resolved.jibun_address,
            zonecode=resolved.zonecode,
            building_name=resolved.building_name,
            address_detail=nest.address_detail,
            full_address=f"{resolved.road_address} {nest.address_detail or ''}".strip(),
            detail_validated=True,
            dong=selected_dong or parsed.dong,
            floor=parsed.floor,
            ho=parsed.ho,
            adm_cd=resolved.adm_cd,
            rn_mgt_sn=resolved.rn_mgt_sn,
            udrt_yn=resolved.udrt_yn,
            buld_mnnm=resolved.buld_mnnm,
            buld_slno=resolved.buld_slno,
            lnbr_mnnm=resolved.lnbr_mnnm,
            lnbr_slno=resolved.lnbr_slno,
            mt_yn=resolved.mt_yn,
            bd_mgt_sn=resolved.bd_mgt_sn,
        )

        _, exclusive_result = await _run_area_pipeline(
            validated_address=validated,
            http_client=http_client,
            service_key=settings.BUILDING_REGISTER_SERVICE_KEY,
        )

        if exclusive_result.area is not None:
            # 외부 API 호출 대기 동안 사용자가 다른 경로로 exclusive_area 를 이미
            # 채웠을 수 있다(다른 탭에서의 수동 PATCH, 동시 resolve-area 등).
            # 최신 상태를 다시 읽어와 lost update 를 방지한다.
            await db.refresh(nest, attribute_names=["exclusive_area", "address_detail"])
            if nest.exclusive_area is not None:
                logger.info(
                    "resolve-area skip overwrite: nest_id=%s already has exclusive_area=%s",
                    nest.id,
                    nest.exclusive_area,
                )
                return NestResolveAreaResponse(
                    exclusive_area=nest.exclusive_area,
                    dong_candidates=[],
                    matched_dong=exclusive_result.matched_dong,
                )

            # 면적이 확정되면 동 정보를 address_detail 에 반영해
            # 후속 자동발급(IROS) 검색에서 동일한 동 정보를 사용하도록 한다.
            # - picker 선택(selected_dong) 경로
            # - dong 없이 호만 입력했는데 ledger 단일 매칭으로 동을 식별한 경로(matched_dong)
            new_detail: str | None = None
            dong_to_apply = selected_dong or exclusive_result.matched_dong
            if dong_to_apply and parsed.ho:
                # dong_to_apply 는 _match_exclusive_use_items 가 반환한 원본 dongNm
                # (예: "가동", "101동") 이므로 그대로 사용. "동" 접미사 재부착 금지.
                detail_parts = [dong_to_apply]
                if parsed.floor:
                    detail_parts.append(f"{parsed.floor}층")
                detail_parts.append(f"{parsed.ho}호")
                candidate = " ".join(detail_parts)
                if candidate != nest.address_detail:
                    new_detail = candidate

            # 덮어쓰기가 create_nest 의 (user_id, address_road, address_detail)
            # 유일성 불변식을 뚫지 않도록 사전 검증.
            if new_detail is not None:
                await _assert_no_duplicate_address(
                    db,
                    user_id=nest.user_id,
                    address_road=nest.address_road,
                    address_detail=new_detail,
                    exclude_nest_id=nest.id,
                )
                nest.address_detail = new_detail

            nest.exclusive_area = exclusive_result.area
            await db.commit()

        return NestResolveAreaResponse(
            exclusive_area=exclusive_result.area,
            dong_candidates=exclusive_result.dong_candidates,
            matched_dong=exclusive_result.matched_dong,
        )
    finally:
        if owns_client:
            await http_client.aclose()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _assert_no_duplicate_address(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    address_road: str,
    address_detail: str | None,
    exclude_nest_id: uuid.UUID | None = None,
) -> None:
    """(user_id, address_road, address_detail) 조합으로 활성 둥지 중복 여부 검사.

    INSERT (create_nest) 와 UPDATE (resolve_nest_exclusive_area 의 detail 덮어쓰기)
    양쪽이 공유하는 불변식. resolve 경로는 자기 자신을 후보에서 제외하기 위해
    exclude_nest_id 를 넘긴다.
    """
    detail_cond = (
        Nest.address_detail.is_(None)
        if address_detail is None
        else Nest.address_detail == address_detail
    )
    conditions = [
        Nest.user_id == user_id,
        Nest.address_road == address_road,
        detail_cond,
        Nest.deleted_at.is_(None),
    ]
    if exclude_nest_id is not None:
        conditions.append(Nest.id != exclude_nest_id)
    duplicate = await db.execute(select(Nest.id).where(*conditions))
    if duplicate.scalar_one_or_none() is not None:
        raise NestDuplicateAddressException()


async def _get_property_type_id(
    db: AsyncSession, property_type_enum: PropertyTypeEnum
) -> int:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        property_type_enum (PropertyTypeEnum): 조회할 주택유형 enum

    Output:
        int: property_type 테이블의 PK (type_id)

    Exception:
        PropertyTypeNotFoundException(404): 해당 enum에 매핑된 레코드가 없는 경우

    Description:
        PropertyTypeEnum 값으로 property_type 테이블을 조회하여 PK를 반환합니다.
    """
    result = await db.execute(
        select(PropertyType.id).where(PropertyType.code == property_type_enum)
    )
    type_id = result.scalar_one_or_none()
    if not type_id:
        raise PropertyTypeNotFoundException()
    return type_id


def _to_nest_data(
    nest: Nest,
    issuance_map: dict[str, dict[str, Any]] | None = None,
    include_file_url: bool = False,
    latest_clause_results: list[ClauseLatestResultData] | None = None,
) -> NestData:
    """
    Input:
        nest (Nest): 둥지 ORM 객체
        issuance_map (dict | None): document_type별 사용자 노출 발급 정보
            예: {"REGISTRY": {"task_id": ..., "status": ..., "has_file": ..., "file_url": ...}, ...}
        include_file_url (bool): True이면 사용자에게 노출된 file_url을 포함 (상세용)

    Output:
        NestData: API 응답용 Pydantic 스키마
    """
    registry = (issuance_map or {}).get("REGISTRY", {})
    ledger = (issuance_map or {}).get("LEDGER", {})

    return NestData(
        id=nest.id,
        user_id=nest.user_id,
        type_id=nest.type_id,
        property_type=nest.property_type.code if nest.property_type else None,
        contract_type=nest.contract_type,
        address_road=nest.address_road,
        address_detail=nest.address_detail,
        name=nest.name,
        deposit=nest.deposit,
        rent=nest.rent,
        exclusive_area=nest.exclusive_area,
        is_violation_building=nest.is_violation_building,
        memo=nest.memo,
        created_at=nest.created_at,
        updated_at=nest.updated_at,
        latest_registry_task_id=registry.get("task_id"),
        latest_ledger_task_id=ledger.get("task_id"),
        latest_registry_status=registry.get("status"),
        latest_ledger_status=ledger.get("status"),
        has_registry_file=registry.get("has_file", False),
        has_ledger_file=ledger.get("has_file", False),
        latest_registry_file_url=registry.get("file_url") if include_file_url else None,
        latest_ledger_file_url=ledger.get("file_url") if include_file_url else None,
        clauses=nest.clauses,
        latest_clause_results=latest_clause_results or [],
    )


async def _build_clause_latest_results(
    db: AsyncSession,
    nest: Nest,
) -> list[ClauseLatestResultData]:
    """Nest.clauses 순서에 맞춰 최신 특약 분석 task 상태를 구성한다.

    Input:
        db (AsyncSession): 비동기 DB 세션
        nest (Nest): 대상 둥지 ORM 객체

    Output:
        list[ClauseLatestResultData]: 저장된 특약별 최신 task 상태

    Description:
        `get_latest_clause_tasks_by_input`이 반환한 맵을 `nest.clauses` 순서로 재배열한다.
        task가 없는 특약도 null 상태 row로 내려 FE가 입력 행을 그대로 복원할 수 있게 한다.
    """
    clauses = nest.clauses or []
    latest_by_clause = await get_latest_clause_tasks_by_input(db, nest.id, clauses)
    results: list[ClauseLatestResultData] = []

    for clause in clauses:
        task = latest_by_clause.get(clause)
        if task is None:
            results.append(ClauseLatestResultData(input_clause=clause))
            continue

        analysis_data = (
            ClauseAnalysisData.model_validate(task.analysis)
            if task.status == TaskStatusEnum.SUCCESS and task.analysis is not None
            else None
        )
        results.append(
            ClauseLatestResultData(
                input_clause=clause,
                task_id=task.id,
                status=task.status,
                error_code=task.error_code,
                analysis=analysis_data,
            )
        )

    return results


async def _build_issuance_map_for_nests(
    db: AsyncSession,
    nest_ids: list[uuid.UUID],
    include_file_url: bool = False,
) -> dict[uuid.UUID, dict[str, dict[str, Any]]]:
    """둥지 ID 목록에 대해 사용자에게 노출된 최신 task 상태와 최신 성공 파일을 분리 조회한다.

    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_ids (list[uuid.UUID]): 조회할 둥지 ID 목록
        include_file_url (bool): True이면 사용자에게 노출된 최신 SUCCESS 파일의 presigned URL을 entry에 포함

    Output:
        dict[nest_id, dict[doc_type_key, {"task_id"?: ..., "status"?: ..., "has_file": ..., "file_url"?: ...}]]

    Description:
        - status는 visible_to_user_at이 있는 가장 최근 IssuanceTask(모든 status 포함)의 status.
        - has_file 및 file_url은 visible_to_user_at이 있는 가장 최근 SUCCESS + file_id
          IssuanceTask를 기준으로 산정. 최신 task가 FAILED/PROCESSING이어도 과거 노출 성공 파일이
          있으면 has_file=True, file_url도 제공됨.
        - 둥지 생성 시 자동 발급되어 아직 사용자가 명시적으로 요청하지 않은 task/file은 제외한다.
    """
    if not nest_ids:
        return {}

    # 사용자에게 노출된 최신 task (status 용): 모든 status 포함 ROW_NUMBER 파티션
    latest_ranked = (
        select(
            IssuanceTask.id,
            IssuanceTask.nest_id,
            IssuanceTask.document_type,
            IssuanceTask.status,
            func.row_number()
            .over(
                partition_by=[IssuanceTask.nest_id, IssuanceTask.document_type],
                order_by=IssuanceTask.created_at.desc(),
            )
            .label("rn"),
        )
        .where(
            IssuanceTask.nest_id.in_(nest_ids),
            IssuanceTask.visible_to_user_at.is_not(None),
        )
        .subquery()
    )
    latest_query = select(
        latest_ranked.c.id,
        latest_ranked.c.nest_id,
        latest_ranked.c.document_type,
        latest_ranked.c.status,
    ).where(latest_ranked.c.rn == 1)
    latest_rows = (await db.execute(latest_query)).all()

    # 사용자에게 노출된 최신 SUCCESS task (has_file / file_url 용)
    success_ranked = (
        select(
            IssuanceTask.nest_id,
            IssuanceTask.document_type,
            IssuanceTask.file_id,
            func.row_number()
            .over(
                partition_by=[IssuanceTask.nest_id, IssuanceTask.document_type],
                order_by=IssuanceTask.created_at.desc(),
            )
            .label("rn"),
        )
        .where(
            IssuanceTask.nest_id.in_(nest_ids),
            IssuanceTask.status == TaskStatusEnum.SUCCESS,
            IssuanceTask.file_id.is_not(None),
            IssuanceTask.visible_to_user_at.is_not(None),
        )
        .subquery()
    )
    success_query = select(
        success_ranked.c.nest_id,
        success_ranked.c.document_type,
        success_ranked.c.file_id,
    ).where(success_ranked.c.rn == 1)
    success_rows = (await db.execute(success_query)).all()

    def _doc_key(doc_type: Any) -> str:
        return doc_type if isinstance(doc_type, str) else doc_type.value

    result: dict[uuid.UUID, dict[str, dict[str, Any]]] = {}

    for row in latest_rows:
        entry = result.setdefault(row.nest_id, {}).setdefault(
            _doc_key(row.document_type), {}
        )
        entry["task_id"] = row.id
        entry["status"] = row.status
        entry["has_file"] = False  # 기본값, 아래 루프에서 덮어씀

    for row in success_rows:
        entry = result.setdefault(row.nest_id, {}).setdefault(
            _doc_key(row.document_type), {}
        )
        entry["has_file"] = True

        if include_file_url and row.file_id:
            file_record = await db.get(File, row.file_id)
            if (
                file_record
                and file_record.s3_url
                and (
                    row.document_type != DocumentTypeEnum.LEDGER
                    or file_record.file_role == FileRoleEnum.PRIMARY
                )
            ):
                entry["file_url"] = generate_presigned_url(file_record.s3_url)

    return result


async def initialize_checklist_for_nest(
    db: AsyncSession,
    nest_id: uuid.UUID,
    context: NestContext,
) -> list[ChecklistStatus]:
    """
    Input:
        db (AsyncSession): 비동기 DB 세션
        nest_id (uuid.UUID): 체크리스트를 초기화할 둥지 ID
        context (NestContext): 팩토리 파이프라인 실행에 필요한 둥지 계약 정보

    Output:
        list[ChecklistStatus]: 생성된 ChecklistStatus 목록

    Exception:
        NestChecklistAlreadyInitializedException(409): 해당 둥지에 체크리스트가 이미 존재할 경우

    Description:
        NestContext 기반 팩토리 파이프라인으로 item_key 목록을 결정하고,
        PREREQUISITE_MAP에 따라 초기 status(LOCKED/TODO)를 부여하여
        ChecklistStatus 레코드를 생성합니다. commit은 호출부 책임입니다.
    """
    existing = await db.scalar(
        select(ChecklistStatus).where(ChecklistStatus.nest_id == nest_id).limit(1)
    )
    if existing is not None:
        raise NestChecklistAlreadyInitializedException()

    keys = build_checklist_keys(context)
    keys_set = set(keys)

    statuses = [
        ChecklistStatus(
            nest_id=nest_id,
            item_key=key,
            status=(
                ChecklistStatusEnum.LOCKED
                if any(p in keys_set for p in PREREQUISITE_MAP.get(key, []))
                else ChecklistStatusEnum.TODO
            ),
        )
        for key in keys
    ]
    db.add_all(statuses)
    await db.flush()
    return statuses


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


async def get_nests(db: AsyncSession, user_id: uuid.UUID) -> list[NestData]:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        user_id (uuid.UUID): 조회 사용자 ID

    Output:
        list[NestData]: 사용자의 둥지 목록 (생성일 오름차순, 사용자 노출 발급 상태 포함)

    Exception:
        없음

    Description:
        인증된 사용자가 소유한 둥지 전체를 생성일 오름차순으로 조회합니다.
        각 둥지의 사용자 노출 등기부등본/건축물대장 발급 상태(task_id, status)를 포함합니다.
    """
    result = await db.execute(
        select(Nest)
        .options(selectinload(Nest.property_type))
        .where(Nest.user_id == user_id)
        .order_by(Nest.created_at.asc())
    )
    nests = result.scalars().all()

    issuance_map = await _build_issuance_map_for_nests(
        db,
        [n.id for n in nests],
        include_file_url=False,
    )

    return [_to_nest_data(n, issuance_map.get(n.id)) for n in nests]


async def get_nest(
    db: AsyncSession, nest_id: uuid.UUID, user_id: uuid.UUID
) -> NestData:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        nest_id (uuid.UUID): 조회할 둥지 ID
        user_id (uuid.UUID): 조회 사용자 ID

    Output:
        NestData: 둥지 상세 정보 (사용자 노출 발급 상태 + presigned file URL 포함)

    Exception:
        NestNotFoundException(404): 둥지가 존재하지 않는 경우
        NestPermissionException(403): 소유권이 없는 경우

    Description:
        둥지 ID로 단건 조회 후 소유권을 검증하여 상세 정보를 반환합니다.
        사용자 노출 등기부등본/건축물대장 발급 상태와 presigned 다운로드 URL을 포함합니다.
    """
    result = await db.execute(
        select(Nest).options(selectinload(Nest.property_type)).where(Nest.id == nest_id)
    )
    nest = result.scalar_one_or_none()
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    issuance_map = await _build_issuance_map_for_nests(
        db,
        [nest.id],
        include_file_url=True,
    )
    latest_clause_results = await _build_clause_latest_results(db, nest)

    return _to_nest_data(
        nest,
        issuance_map.get(nest.id),
        include_file_url=True,
        latest_clause_results=latest_clause_results,
    )


async def create_nest(
    db: AsyncSession, user_id: uuid.UUID, payload: NestCreateRequest
) -> NestData:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        user_id (uuid.UUID): 생성 사용자 ID
        payload (NestCreateRequest): 둥지 생성 요청 데이터

    Output:
        NestData: 생성된 둥지 정보

    Exception:
        PropertyTypeNotFoundException(404): 주택유형 시드 데이터 없음
        NestDuplicateAddressException(409): 동일 사용자의 활성 둥지 중 같은 도로명 주소 + 상세 주소가 이미 존재

    Description:
        1. 동일 사용자의 활성 둥지 중 같은 도로명 주소 + 상세 주소 중복 여부 검증
        2. 프론트에서 확정된 property_type으로 PropertyType 테이블의 type_id 조회
        3. Nest INSERT
        4. 체크리스트 초기화 (주택유형에 매핑된 ChecklistStatus 생성)
        5. commit (한 트랜잭션)
        6. Celery 건축물대장 PDF 발급 dispatch (fire-and-forget)
    """
    await _assert_no_duplicate_address(
        db,
        user_id=user_id,
        address_road=payload.address_road,
        address_detail=payload.address_detail,
    )

    type_id = await _get_property_type_id(db, payload.property_type)

    nest = Nest(
        user_id=user_id,
        type_id=type_id,
        name=payload.name,
        address_road=payload.address_road,
        address_detail=payload.address_detail,
        contract_type=payload.contract_type,
        deposit=payload.deposit,
        rent=payload.rent,
        exclusive_area=payload.exclusive_area,
        memo=payload.memo,
    )
    db.add(nest)
    await db.flush()

    context = NestContext(
        property_type=payload.property_type,
        contract_type=payload.contract_type,
        deposit=payload.deposit // 10_000,  # 원 → 만원 단위 변환
        rent=payload.rent // 10_000,
        address_road=payload.address_road,
    )
    await initialize_checklist_for_nest(db, nest.id, context)

    await db.commit()
    await db.refresh(nest, attribute_names=["property_type"])

    try:
        from app.domains.checklist.services.issuance_service import request_issuance

        from app.models.enums import IssuanceTriggeredByEnum

        await request_issuance(
            db,
            nest.id,
            user_id,
            DocumentTypeEnum.LEDGER,
            triggered_by=IssuanceTriggeredByEnum.AUTO,
        )
    except Exception:
        logger.exception("건축물대장 발급 dispatch 실패: nest_id=%s", nest.id)

    return _to_nest_data(nest)


async def update_nest(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: NestUpdateRequest,
) -> NestData:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        nest_id (uuid.UUID): 수정할 둥지 ID
        user_id (uuid.UUID): 수정 사용자 ID
        payload (NestUpdateRequest): 수정 요청 데이터 (name·memo·exclusive_area 변경 가능, None 필드는 변경 없음)

    Output:
        NestData: 수정된 둥지 정보

    Exception:
        NestNotFoundException(404): 둥지가 존재하지 않는 경우
        NestPermissionException(403): 소유권이 없는 경우

    Description:
        인증된 사용자가 소유한 둥지의 이름·메모·전용면적을 수정합니다.
        전용면적은 상세 페이지 수동 입력 fallback 용. 계약 유형·보증금·월세·
        주택유형은 생성 후 변경 불가입니다.
    """
    result = await db.execute(
        select(Nest).options(selectinload(Nest.property_type)).where(Nest.id == nest_id)
    )
    nest = result.scalar_one_or_none()
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    update_data = payload.model_dump(exclude_unset=True)
    clauses_changed = "clauses" in update_data
    raw_clauses = update_data.pop("clauses", None)

    for field, value in update_data.items():
        setattr(nest, field, value)

    if clauses_changed:
        nest.clauses = (
            None
            if raw_clauses is None
            else normalize_clause_texts(raw_clauses, allow_empty=True)
        )
        await db.flush()
        await sync_contract_analyze_status(db, nest.id)

    await db.commit()
    await db.refresh(nest, attribute_names=["property_type"])

    issuance_map = await _build_issuance_map_for_nests(
        db,
        [nest.id],
        include_file_url=True,
    )
    latest_clause_results = await _build_clause_latest_results(db, nest)
    return _to_nest_data(
        nest,
        issuance_map.get(nest.id),
        include_file_url=True,
        latest_clause_results=latest_clause_results,
    )


async def delete_nest(db: AsyncSession, nest_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """
    Input:
        db (AsyncSession): 데이터베이스 비동기 세션
        nest_id (uuid.UUID): 삭제할 둥지 ID
        user_id (uuid.UUID): 삭제 사용자 ID

    Exception:
        NestNotFoundException(404): 둥지가 존재하지 않는 경우
        NestPermissionException(403): 소유권이 없는 경우

    Description:
        Hard delete. CASCADE로 ChecklistStatus, IssuanceTask 삭제.
        File, LLMReport는 SET_NULL로 nest_id만 해제.
    """
    result = await db.execute(select(Nest).where(Nest.id == nest_id))
    nest = result.scalar_one_or_none()
    if not nest:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    await db.delete(nest)
    await db.commit()
