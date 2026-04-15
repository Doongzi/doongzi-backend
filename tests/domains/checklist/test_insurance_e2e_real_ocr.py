"""보증보험 가입 가능 여부 E2E 테스트 - 실제 OCR 데이터 사용.

실제 등기부등본 OCR 데이터(동광팰리스 304호)를 사용하여 전체 파이프라인을 검증한다.
- 주소 모듈 연동
- 시세 모듈 연동 (상세 소스 로깅)
- 건축물대장 API 연동 (위반건축물 확인)
- 보증보험 결격 사유 출력

Note:
    이 테스트는 로컬 환경에서 실제 OCR 데이터로 검증 완료되었습니다.
    단, 원본 OCR JSON 파일은 개인정보를 포함하고 있어
    git에 커밋할 수 없습니다. 파일이 없으면 테스트가 자동으로 스킵됩니다.

    로컬 테스트 실행 시 아래 파일이 프로젝트 루트에 있어야 합니다:
    - 2.서울특별시_중구_황학동_1572_동광팰리스_제3층_제304호.json

테스트 실행법:
make up
make migrate

docker compose --env-file .env.local \
    -f deploy/docker-compose.yml -f deploy/docker-compose.local.yml \
    exec app pytest tests/domains/checklist/test_insurance_e2e_real_ocr.py -v -o addopts=""
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import create_access_token
from app.models.analysis import File
from app.models.enums import (
    ContractTypeEnum,
    DocumentTypeEnum,
    PropertyTypeEnum,
    ProviderEnum,
)
from app.models.nest import Nest, PropertyType
from app.models.user import User

# 시세 조회 관련
from app.domains.price.address import ResolvedAddress
from app.domains.price.enums import HousingType
from app.domains.price.schemas import EnrichedPriceQuery
from app.domains.price.service import get_price

# 건축물대장 관련
from app.domains.nest.utils.building_ledger import (
    call_building_ledger_title,
    _extract_items,
    build_ledger_address_params,
)

# 주소 검증 관련
from app.domains.nest.utils.address_validation import NestJusoAddressValidator
from app.domains.nest.schemas import DaumPostcodeAddressPayload


settings = get_settings()


# ---------------------------------------------------------------------------
# OCR 데이터 로드
# ---------------------------------------------------------------------------

OCR_DATA_PATH = Path(__file__).parent.parent.parent.parent / (
    "2.서울특별시_중구_황학동_1572_동광팰리스_제3층_제304호.json"
)

# 실제 OCR 파일 존재 여부 (git에 커밋되지 않으므로 CI에서는 스킵됨)
HAS_REAL_OCR_FILE = OCR_DATA_PATH.exists()

# 실제 OCR 파일이 필요한 테스트에 적용할 스킵 조건
skip_without_ocr_file = pytest.mark.skipif(
    not HAS_REAL_OCR_FILE,
    reason=f"실제 OCR 데이터 파일 없음: {OCR_DATA_PATH.name} (로컬 테스트 완료, git 미포함)",
)


def load_ocr_data() -> dict:
    """실제 OCR JSON 파일을 로드합니다."""
    with open(OCR_DATA_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# 헬퍼 함수
# ---------------------------------------------------------------------------


async def _create_user(db_session: AsyncSession) -> User:
    """테스트용 사용자를 생성합니다."""
    suffix = uuid.uuid4().hex[:8]
    user = User(
        email=f"e2e_real_ocr_{suffix}@example.com",
        nickname=f"E2E테스터{suffix}",
        provider=ProviderEnum.LOCAL,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def _create_property_type(
    db_session: AsyncSession,
    code: PropertyTypeEnum = PropertyTypeEnum.OFFICETEL,
) -> PropertyType:
    """테스트용 주택 유형을 생성합니다."""
    pt = PropertyType(code=code, name=code.name_ko)
    db_session.add(pt)
    await db_session.commit()
    await db_session.refresh(pt)
    return pt


async def _create_nest(
    db_session: AsyncSession,
    user_id: uuid.UUID,
    type_id: int,
    address: str,
    name: str,
    deposit: int,
    exclusive_area: float | None = None,
    is_violation_building: bool | None = None,
) -> Nest:
    """테스트용 둥지를 생성합니다."""
    nest = Nest(
        user_id=user_id,
        type_id=type_id,
        address_road=address,
        contract_type=ContractTypeEnum.JEONSE,
        deposit=deposit,
        rent=0,
        name=name,
        exclusive_area=exclusive_area,
        is_violation_building=is_violation_building,
    )
    db_session.add(nest)
    await db_session.commit()
    await db_session.refresh(nest)
    return nest


async def _create_registry_file(
    db_session: AsyncSession,
    nest_id: uuid.UUID,
    ocr_text: dict,
) -> File:
    """테스트용 등기부등본 파일을 생성합니다."""
    file = File(
        nest_id=nest_id,
        document_type=DocumentTypeEnum.REGISTRY,
        s3_url="https://test-bucket.s3.amazonaws.com/registry.pdf",
        ocr_text=ocr_text,
    )
    db_session.add(file)
    await db_session.commit()
    await db_session.refresh(file)
    return file


def _auth_headers(user_id: uuid.UUID) -> dict[str, str]:
    """테스트용 Authorization 헤더를 생성합니다."""
    token = create_access_token({"sub": str(user_id)})
    return {"Authorization": f"Bearer {token}"}


def _url(nest_id: uuid.UUID) -> str:
    return f"/api/v1/nests/{nest_id}/analysis/insurance"


# ---------------------------------------------------------------------------
# 시세 조회 상세 로깅
# ---------------------------------------------------------------------------


async def _fetch_price_with_details(
    db_session: AsyncSession,
    address: str,
    building_name: str,
    exclusive_area: float,
    deposit: int,
) -> dict:
    """시세를 직접 조회하고 상세 정보를 반환합니다."""
    resolved_address = ResolvedAddress(
        road_address=address,
        jibun_address=None,
        sido="",
        sigungu="",
        bjdong="",
        bonbun="",
        bubun="",
        pnu_code="",
        bjdong_code="",
        sigungu_code="",
        building_name=building_name,
    )

    query = EnrichedPriceQuery(
        address=resolved_address,
        housing_type=HousingType.OFFICETEL,
        exclusive_area=exclusive_area,
        floor=None,
        dong=None,
        ho=None,
        deposit=deposit,
        completion_date=None,
    )

    async with httpx.AsyncClient() as http_client:
        result = await get_price(db_session, http_client, query)

    if result:
        return {
            "price": result.price,
            "source": result.source,
            "price_type": result.price_type,
            "rank": result.rank,
            "cached": result.cached,
            "requires_manual_input": result.requires_manual_input,
            "raw_data": result.raw_data,
        }
    return {}


# ---------------------------------------------------------------------------
# 건축물대장 API 호출
# ---------------------------------------------------------------------------


async def _fetch_building_ledger_info_from_address(
    road_address: str,
    address_detail: str | None = None,
) -> dict:
    """주소를 기반으로 건축물대장 표제부 API를 호출하여 위반건축물 여부를 확인합니다.

    1. 주소 검증 API로 법정동코드, 본번, 부번 조회
    2. 건축물대장 표제부 API 호출
    """
    async with httpx.AsyncClient() as http_client:
        try:
            # 1. 주소 검증 API로 법정동코드 조회
            validator = NestJusoAddressValidator(
                http_client=http_client,
                search_api_key=settings.JUSO_API_KEY,
                detail_api_key=settings.JUSO_DETAIL_API_KEY,
            )

            # DaumPostcodeAddressPayload 생성 (최소 필수 정보만)
            payload = DaumPostcodeAddressPayload(
                road_address=road_address,
                address=road_address,
            )

            validated = await validator.validate(
                selected_address=payload,
                address_detail=address_detail,
            )

            print("  주소 검증 결과:")
            print(f"    - adm_cd: {validated.adm_cd}")
            print(f"    - lnbr_mnnm (본번): {validated.lnbr_mnnm}")
            print(f"    - lnbr_slno (부번): {validated.lnbr_slno}")
            print(f"    - mt_yn (산): {validated.mt_yn}")

            # 2. 건축물대장 API 파라미터 생성
            address_params = build_ledger_address_params(validated)

            # 3. 건축물대장 표제부 API 호출
            raw_response = await call_building_ledger_title(
                address_params=address_params,
                http_client=http_client,
                service_key=settings.BUILDING_REGISTER_SERVICE_KEY,
            )
            items = _extract_items(raw_response)

            if items:
                # 위반건축물 여부 필드: vltnGbCdNm (위반/정상)
                first_item = items[0]
                return {
                    "found": True,
                    "main_purpose": first_item.get("mainPurpsCdNm", ""),
                    "etc_purpose": first_item.get("etcPurps", ""),
                    "violation_status": first_item.get("vltnGbCdNm", ""),
                    "building_name": first_item.get("bldNm", ""),
                    "total_floor_cnt": first_item.get("totDongTotArea", ""),
                    "raw_item": first_item,
                }
            return {"found": False, "error": "No items in response"}
        except Exception as e:
            return {"found": False, "error": str(e)}


# ---------------------------------------------------------------------------
# E2E 테스트: 실제 OCR 데이터 사용
# ---------------------------------------------------------------------------


@skip_without_ocr_file
@pytest.mark.asyncio
async def test_insurance_with_real_ocr_donggwang_palace(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    실제 OCR 데이터(동광팰리스 304호)로 보증보험 판정 전체 파이프라인 테스트.

    물건 정보:
    - 주소: 서울특별시 중구 난계로17길 16 (동광팰리스)
    - 층/호: 3층 304호
    - 전용면적: 35.94㎡
    - 건물유형: 오피스텔

    갑구 분석 결과 (권리침해 사항):
    - 순위 3: 가압류 (6,970만원, 수협은행)
    - 순위 4: 강제경매개시결정 (한국주택금융공사)
    - 순위 5: 압류 (동고양세무서장)

    을구 분석 결과:
    - 순위 1: 근저당권설정 (48억원) → canceled (말소됨)
    - 순위 3: 주택임차권 (2.83억원, 임차권등기명령)

    예상 결과:
    - 상태: INELIGIBLE
    - 권리침해: True (경매, 압류, 가압류)
    - 선순위채권: 283,000,000원 (주택임차권)
    - 결격 사유: RIGHTS_INFRINGEMENT, COLLATERAL_RATIO_EXCEEDED, PRIOR_LIEN_RATIO_EXCEEDED
    """
    # 1. 테스트 데이터 준비
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session, PropertyTypeEnum.OFFICETEL)

    # 실제 주소와 보증금 설정 (테스트용 보증금: 2억8천만원 - OCR 데이터 기준)
    nest = await _create_nest(
        db_session,
        user_id=user.id,
        type_id=pt.id,
        address="서울특별시 중구 난계로17길 16",
        name="동광팰리스",
        deposit=280_000_000,  # 2.8억
        exclusive_area=35.94,  # 전용면적
    )

    # 실제 OCR 데이터 로드 및 파일 생성
    ocr_data = load_ocr_data()
    await _create_registry_file(db_session, nest.id, ocr_data)

    # 2. API 호출
    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    # 3. 응답 검증
    assert response.status_code == 200, f"Response: {response.text}"
    data = response.json()["data"]

    # 기본 구조 검증
    assert "status" in data
    assert "eligible" in data
    assert "ineligible_reasons" in data
    assert "warnings" in data
    assert "analysis" in data

    # 분석 결과 출력 (디버깅용)
    print("\n" + "=" * 60)
    print("보증보험 가입 가능 여부 분석 결과")
    print("=" * 60)
    print(f"상태: {data['status']}")
    print(f"가입 가능: {data['eligible']}")

    print("\n[분석 상세]")
    analysis = data["analysis"]
    print(f"  - 지역: {analysis['region']}")
    print(f"  - 보증금: {analysis['deposit']:,}원")
    print(f"  - 보증금 한도: {analysis['deposit_limit']:,}원")
    print(
        f"  - 시세: {analysis['estimated_price']:,}원"
        if analysis["estimated_price"]
        else "  - 시세: 미조회"
    )
    print(f"  - 선순위채권 합계: {analysis['prior_lien_total']:,}원")
    print(
        f"  - 선순위채권비율: {analysis['prior_lien_ratio']}%"
        if analysis["prior_lien_ratio"]
        else "  - 선순위채권비율: -"
    )
    print(
        f"  - 담보인정비율: {analysis['collateral_ratio']}%"
        if analysis["collateral_ratio"]
        else "  - 담보인정비율: -"
    )
    print(f"  - OCR 데이터 존재: {analysis['has_ocr_data']}")
    print(f"  - 권리침해 여부: {analysis['has_rights_infringement']}")
    if analysis["rights_infringement_details"]:
        print(f"  - 권리침해 상세: {analysis['rights_infringement_details']}")

    if data["ineligible_reasons"]:
        print("\n[결격 사유]")
        for reason in data["ineligible_reasons"]:
            print(f"  - [{reason['code']}] {reason['message']}")

    if data["warnings"]:
        print("\n[경고 사항]")
        for warning in data["warnings"]:
            print(f"  - {warning}")

    print("=" * 60 + "\n")

    # 4. OCR 파싱 결과 검증
    assert analysis["has_ocr_data"] is True

    # 4-1. 갑구 권리침해 탐지 검증
    assert analysis["has_rights_infringement"] is True, (
        "갑구에 경매/압류/가압류가 있어야 함"
    )
    rights = analysis["rights_infringement_details"]
    assert "가압류" in rights or "압류" in rights or "경매" in rights, (
        f"권리침해 상세에 경매/압류/가압류 포함: {rights}"
    )

    # 4-2. 을구 선순위채권 추출 검증
    # 주택임차권 보증금 2.83억원이 선순위채권으로 계산되어야 함
    assert analysis["prior_lien_total"] == 283_000_000, (
        f"주택임차권 보증금 포함: {analysis['prior_lien_total']}"
    )

    # 5. 지역 및 한도 검증
    assert analysis["region"] == "수도권", "서울은 수도권"
    assert analysis["deposit_limit"] == 700_000_000, "수도권 한도는 7억"

    # 6. 보증금이 한도 이내인지 확인
    assert analysis["deposit"] <= analysis["deposit_limit"], "보증금이 한도 이내"

    # 7. 결격 사유 검증
    reason_codes = [r["code"] for r in data["ineligible_reasons"]]
    assert "DEPOSIT_LIMIT_EXCEEDED" not in reason_codes, "보증금 한도는 초과하지 않음"
    assert "RIGHTS_INFRINGEMENT" in reason_codes, "권리침해 결격 사유 필요"
    assert "COLLATERAL_RATIO_EXCEEDED" in reason_codes, (
        "담보인정비율 초과 결격 사유 필요"
    )
    assert "PRIOR_LIEN_RATIO_EXCEEDED" in reason_codes, (
        "선순위채권비율 초과 결격 사유 필요"
    )

    # 8. 최종 판정 검증
    assert data["status"] == "INELIGIBLE", "보증보험 가입 불가 판정"
    assert data["eligible"] is False


@skip_without_ocr_file
@pytest.mark.asyncio
async def test_insurance_full_pipeline_with_price_and_ledger(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    전체 파이프라인 테스트: 시세 상세 조회 + 건축물대장 API + 보증보험 판정.

    이 테스트는 각 모듈을 개별적으로 호출하여 상세 정보를 로깅합니다.
    """
    print("\n" + "=" * 70)
    print("전체 파이프라인 E2E 테스트 - 동광팰리스 304호")
    print("=" * 70)

    # 1. 테스트 데이터 준비
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session, PropertyTypeEnum.OFFICETEL)

    ADDRESS = "서울특별시 중구 난계로17길 16"
    BUILDING_NAME = "동광팰리스"
    EXCLUSIVE_AREA = 35.94
    DEPOSIT = 280_000_000

    # 2. 시세 직접 조회 (상세 로깅)
    print("\n[1단계: 시세 조회]")
    print("-" * 50)
    price_info = await _fetch_price_with_details(
        db_session,
        ADDRESS,
        BUILDING_NAME,
        EXCLUSIVE_AREA,
        DEPOSIT,
    )

    if price_info:
        print(f"  시세: {price_info.get('price', 0):,}원")
        print(f"  소스: {price_info.get('source', '-')}")
        print(f"  시세 유형: {price_info.get('price_type', '-')}")
        print(f"  Waterfall Rank: {price_info.get('rank', '-')}")
        print(f"  캐시 히트: {price_info.get('cached', False)}")
        print(f"  수동 입력 필요: {price_info.get('requires_manual_input', False)}")
        if price_info.get("raw_data"):
            print(f"  원본 데이터 키: {list(price_info['raw_data'].keys())}")
    else:
        print("  시세 조회 실패")

    # 3. 건축물대장 API 호출 (위반건축물 확인)
    # 주소 기반으로 법정동 코드를 자동 조회
    print("\n[2단계: 건축물대장 조회]")
    print("-" * 50)
    ledger_info = await _fetch_building_ledger_info_from_address(
        road_address=ADDRESS,
        address_detail="3층 304호",
    )

    if ledger_info.get("found"):
        print(f"  건물명: {ledger_info.get('building_name', '-')}")
        print(f"  주용도: {ledger_info.get('main_purpose', '-')}")
        print(f"  기타용도: {ledger_info.get('etc_purpose', '-')}")
        print(f"  위반건축물 여부: {ledger_info.get('violation_status', '-')}")
        is_violation = ledger_info.get("violation_status", "") == "위반"
    else:
        print(f"  조회 실패: {ledger_info.get('error', 'Unknown error')}")
        is_violation = None

    # 4. 둥지 생성 (위반건축물 여부 포함)
    print("\n[3단계: 보증보험 판정]")
    print("-" * 50)

    nest = await _create_nest(
        db_session,
        user_id=user.id,
        type_id=pt.id,
        address=ADDRESS,
        name=BUILDING_NAME,
        deposit=DEPOSIT,
        exclusive_area=EXCLUSIVE_AREA,
        is_violation_building=is_violation,
    )

    # OCR 데이터 로드 및 파일 생성
    ocr_data = load_ocr_data()
    await _create_registry_file(db_session, nest.id, ocr_data)

    # 5. 보증보험 API 호출
    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    analysis = data["analysis"]

    print(f"  판정 결과: {data['status']}")
    print(f"  가입 가능: {data['eligible']}")
    print(f"  지역: {analysis['region']}")
    print(f"  보증금: {analysis['deposit']:,}원")
    print(
        f"  시세: {analysis['estimated_price']:,}원"
        if analysis["estimated_price"]
        else "  시세: 미조회"
    )
    print(
        f"  담보인정비율: {analysis['collateral_ratio']}%"
        if analysis["collateral_ratio"]
        else "  담보인정비율: -"
    )
    print(
        f"  선순위채권비율: {analysis['prior_lien_ratio']}%"
        if analysis["prior_lien_ratio"]
        else "  선순위채권비율: -"
    )
    print(f"  위반건축물: {analysis['is_violation_building']}")

    if data["ineligible_reasons"]:
        print("\n  [결격 사유]")
        for reason in data["ineligible_reasons"]:
            print(f"    - [{reason['code']}] {reason['message']}")

    if data["warnings"]:
        print("\n  [경고]")
        for warning in data["warnings"]:
            print(f"    - {warning}")

    print("\n" + "=" * 70 + "\n")

    # 검증
    assert analysis["has_ocr_data"] is True
    assert analysis["region"] == "수도권"


@skip_without_ocr_file
@pytest.mark.asyncio
async def test_insurance_with_real_ocr_high_deposit(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    실제 OCR 데이터 + 높은 보증금으로 결격 사유 확인.

    동일 물건에 보증금 8억으로 설정하여 한도 초과 결격 사유 확인.
    """
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session, PropertyTypeEnum.OFFICETEL)

    nest = await _create_nest(
        db_session,
        user_id=user.id,
        type_id=pt.id,
        address="서울특별시 중구 난계로17길 16",
        name="동광팰리스",
        deposit=800_000_000,  # 8억 (수도권 한도 7억 초과)
        exclusive_area=35.94,
    )

    ocr_data = load_ocr_data()
    await _create_registry_file(db_session, nest.id, ocr_data)

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 200
    data = response.json()["data"]

    # 결격 사유 확인
    assert data["status"] == "INELIGIBLE"
    assert data["eligible"] is False

    reason_codes = [r["code"] for r in data["ineligible_reasons"]]
    assert "DEPOSIT_LIMIT_EXCEEDED" in reason_codes

    print("\n[보증금 초과 테스트 결과]")
    for reason in data["ineligible_reasons"]:
        print(f"  - [{reason['code']}] {reason['message']}")


@skip_without_ocr_file
@pytest.mark.asyncio
async def test_insurance_analysis_detail_fields(
    client_with_db: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    분석 상세 필드가 모두 올바르게 반환되는지 확인.
    """
    user = await _create_user(db_session)
    pt = await _create_property_type(db_session, PropertyTypeEnum.OFFICETEL)

    nest = await _create_nest(
        db_session,
        user_id=user.id,
        type_id=pt.id,
        address="서울특별시 중구 난계로17길 16",
        name="동광팰리스",
        deposit=280_000_000,
        exclusive_area=35.94,
    )

    ocr_data = load_ocr_data()
    await _create_registry_file(db_session, nest.id, ocr_data)

    response = await client_with_db.post(
        _url(nest.id),
        headers=_auth_headers(user.id),
        json={},
    )

    assert response.status_code == 200
    analysis = response.json()["data"]["analysis"]

    # 필수 필드 존재 확인
    required_fields = [
        "deposit",
        "estimated_price",
        "region",
        "deposit_limit",
        "prior_lien_total",
        "prior_lien_ratio",
        "collateral_ratio",
        "is_violation_building",
        "has_ocr_data",
        "has_rights_infringement",
        "rights_infringement_details",
    ]

    for field in required_fields:
        assert field in analysis, f"필드 누락: {field}"

    # 타입 검증
    assert isinstance(analysis["deposit"], int)
    assert isinstance(analysis["deposit_limit"], int)
    assert isinstance(analysis["prior_lien_total"], int)
    assert isinstance(analysis["has_ocr_data"], bool)
    assert isinstance(analysis["has_rights_infringement"], bool)
    assert isinstance(analysis["rights_infringement_details"], list)
