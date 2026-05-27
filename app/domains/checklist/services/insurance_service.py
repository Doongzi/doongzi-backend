"""보증보험 가입 가능 여부 판정 서비스.

HUG 전세보증금반환보증 가입 요건을 기반으로 가입 가능 여부를 판정한다.
진입점은 analyze_insurance_eligibility()이며, 저장된 결과 조회는
get_latest_insurance_analysis()를 쓴다.

아래 임계값(보증금 한도·담보인정비율·선순위채권비율·위반건축물 면제)은 모두
HUG 공식 요건이다. HUG 규정은 개정될 수 있으므로 변경 시 상수와 함께 갱신한다.

══════════════════════════════════════════════════════════════════
■ 판정 항목 (HUG 요건)
══════════════════════════════════════════════════════════════════
1. 전세보증금 한도 — 수도권 7억(DEPOSIT_LIMIT_METROPOLITAN) /
   기타 5억(DEPOSIT_LIMIT_OTHER). 초과 시 사유 DEPOSIT_LIMIT_EXCEEDED.
   수도권 판정: 주소가 서울/인천/경기로 시작하는지로 본다(_is_metropolitan).
2. 담보인정비율 ≤ 90%(COLLATERAL_RATIO_LIMIT_PCT). 초과 시 COLLATERAL_RATIO_EXCEEDED.
       collateral_ratio = (선순위채권 + 보증금) / 시세 × 100
3. 선순위채권비율 ≤ 60%(PRIOR_LIEN_RATIO_LIMIT_PCT). 초과 시 MORTGAGE_EXCEEDED.
       prior_lien_ratio = 선순위채권 / 시세 × 100
4. 위반건축물 — is_violation_building이면 ILLEGAL_BUILDING. 단 아파트는 HUG
   규정상 면제이므로 체크에서 제외한다.
5. 권리침해 — 등기부 OCR에 경매/압류/가압류/가처분/가등기가 있으면 RIGHTS_INFRINGEMENT.

2번(담보인정비율)과 3번(선순위채권비율)은 별개의 두 기준이다. 담보인정비율은
'선순위채권 + 내 보증금'까지 합친 총 부담을, 선순위채권비율은 '내 보증금을 뺀
선순위채권만'을 본다. 둘 다(시세가 있을 때만) 통과해야 한다.

선순위채권 = 등기부 OCR 근저당 채권최고액(mortgage_total)
           + 등기부 OCR 주택임차권 보증금(tenant_deposit_total, 임차권등기명령)
           + 다가구 선순위임차인(senior_claim_amount, 사용자 입력)
다가구 선순위임차인은 위 60% 비율 판정에는 합산하되, '존재 자체'는 미충족 사유가
아니라 배당순위 리스크를 알리는 warnings로 분리한다(흐름 8-6).
(senior_claim_amount를 다가구만 받는 이유는 can_service 참조: 다가구는 호별
 구분등기가 없어 선순위 임차인 보증금이 등기부에 드러나지 않기 때문.)

══════════════════════════════════════════════════════════════════
■ 최종 상태 판정 (우선순위: INELIGIBLE > PENDING > ELIGIBLE)
══════════════════════════════════════════════════════════════════
- INELIGIBLE (eligible=False): 미충족 사유(reasons)가 1개 이상.
- PENDING    (eligible=None) : 미충족 사유는 없지만 검증을 끝내지 못한 '보류
  사유'가 있을 때. 보류 사유(pending_reasons_count) 트리거:
    · 시세 없음(estimated_price None)        → 2·3번 검증 불가
    · 등기부 OCR 없음(has_ocr_data False)     → 권리관계 검증 불가
    · 위반건축물 정보 없음(아파트 제외)        → 4번 검증 불가
- ELIGIBLE   (eligible=True) : 사유도 보류도 없음.
미충족 사유가 하나라도 확정되면 일부 정보가 빠져 있어도 INELIGIBLE이 PENDING보다
우선한다(확정된 탈락은 추가 정보로 뒤집히지 않으므로). 8-6 다가구 선순위 안내는
정보성 warnings이며 PENDING을 유발하지 않는다.

══════════════════════════════════════════════════════════════════
■ 처리 흐름
══════════════════════════════════════════════════════════════════
[analyze_insurance_eligibility]
  · Nest 조회 + 소유자 권한 검증
  · 같은 둥지 30분 쿨다운(Redis SET NX EX) + 유저당 1시간 10회 rate limit(INCR)
  · _do_insurance_analysis 호출 — 예외 발생 시 쿨다운 해제(즉시 재시도 허용)
[_do_insurance_analysis]
  · 시세 조회(http_client 있을 때만). 주소 정규화(Juso)/시세 실패는 예외로 막지
    않고 estimated_price=None으로 두어 PENDING으로 흐른다.
    (http_client=None이면 시세 기반 2·3번 검증을 통째로 스킵)
  · 등기부(REGISTRY) 최신 OCR 1건 파싱(parse_ocr_for_insurance)
  · 선순위채권 합계 → (시세 있으면) 담보인정비율/선순위채권비율 계산
  · 미충족 사유·경고·보류 카운트 수집 → 최종 상태 판정
  · UnderwaterRiskReport 저장 — 단, 시세가 있을 때만(아래 ■ 한계 참조)

rate limit/쿨다운의 1차 목적(보증보험): price 모듈의 외부 API 호출 자제.
등기부등본에서 규칙 기반으로 권리·선순위를 추출하는 비용은 작지만, 시세 조회는
외부 API(주소 정규화 + 시세)를 타기 때문이다. 따라서 30분 쿨다운/시간당 10회는
사실상 "price 외부 호출을 얼마나 자주 허용할지"에 대한 가드다.
(부차적으로 ① 대량·자동 요청 방지 ② 시세 변동이 느려 단기 재조회 실익이 적음.)

══════════════════════════════════════════════════════════════════
■ PENDING 처리 정책 — 저장하지 않고 '재조회 대신 재분석'을 유도 (의도된 설계)
══════════════════════════════════════════════════════════════════
일부 외부 항목(시세/OCR/위반정보)이 없어도 분석을 막지 않고 PENDING으로
'수행 후 반환'한다. 가진 정보만으로 부분 결과(analysis/warnings)를 즉시 돌려
주는 편이 낫고, 추가로 price 호출을 강제하지 않기 때문이다. 대신 PENDING은
재조회되지 않게 두었다 — 누락 항목은 다음 시도 때 채워졌을 수 있어, 캐시된
PENDING을 다시 보여 주기보다 '새로운 분석'을 하는 편이 정확하기 때문이다.

코드로 구현된 방식(보증보험/깡통은 underwater_risk_report 한 테이블 공유,
저장은 ERD상 가격 컬럼 NOT NULL이라 시세가 있을 때만 수행):
  (a) 시세 없음 PENDING → save_report 가드(estimated_price not None)에 걸려 row
      미저장. 시세가 없으면 재분석은 곧 price 외부 재호출을 의미하므로, (모든
      분석 공통인) 30분 쿨다운이 즉시 재시도를 막아 외부 API 호출 빈도를 제한한다.
  (b) 시세는 있으나 OCR/위반정보 부재 PENDING → row는 저장되지만
      insurance_eligible=None이다. 읽기(get_latest_insurance_analysis)는
      insurance_eligible IS NULL이면 None을 반환하므로 재조회로는 보이지 않는다.
      이때 재분석을 해도 시세는 price 7일 캐시(CACHE_VALID_DAYS)에 적중해 외부
      API를 다시 타지 않으므로, 새 분석으로 누락 항목만 채우면 된다.

따라서 재조회(GET)는 두 경우 모두 None이고, 완전한 결과는 (쿨다운 경과 후)
재분석으로 얻는 것이 설계 의도다. 부분 결과는 분석 직후 응답으로 전달된다.
PENDING은 저장되지 않으므로 운영 가시성은 [INSURANCE_PENDING] 경고 로그가 유일하다.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

import httpx
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.config import get_settings
from app.domains.checklist.schemas import (
    IneligibleReasonData,
    InsuranceAnalysisData,
    InsuranceAnalysisDetail,
    InsuranceReportData,
)
from app.domains.checklist.services.ocr_parser import parse_ocr_for_insurance
from app.domains.checklist.services.report_storage import (
    calculate_risk_level,
    get_latest_report,
    is_stale,
    save_report,
)
from app.domains.checklist.exceptions import (
    InsuranceCooldownException,
    InsuranceUserRateLimitException,
)
from app.domains.nest.exceptions import NestNotFoundException, NestPermissionException
from app.domains.price.clients.juso_client import JusoClient
from app.domains.price.enums import HousingType
from app.domains.price.exceptions import AddressResolutionError
from app.domains.price.schemas import EnrichedPriceQuery
from app.domains.price.service import get_price
from app.models.analysis import File
from app.models.enums import (
    DocumentTypeEnum,
    InsuranceStatusEnum,
    PropertyTypeEnum,
)
from app.models.nest import Nest

logger = logging.getLogger("checklist.insurance_service")

# ────────────────────────────────────────────────────────────────
# 상수
# ────────────────────────────────────────────────────────────────

# 수도권 시/도
METROPOLITAN_AREA = {
    "서울특별시",
    "서울",
    "인천광역시",
    "인천",
    "경기도",
    "경기",
}

# 전세보증금 한도 (원)
DEPOSIT_LIMIT_METROPOLITAN = 700_000_000  # 수도권 7억
DEPOSIT_LIMIT_OTHER = 500_000_000  # 기타 5억

# 비율 한도 (% 단위 — 응답 필드 prior_lien_ratio, collateral_ratio와 단위 일치)
COLLATERAL_RATIO_LIMIT_PCT = 90.0  # 담보인정비율 90%
PRIOR_LIEN_RATIO_LIMIT_PCT = 60.0  # 선순위채권비율 60%

# PropertyTypeEnum → HousingType 매핑
PROPERTY_TO_HOUSING: dict[PropertyTypeEnum, HousingType] = {
    PropertyTypeEnum.APARTMENT: HousingType.APARTMENT,
    PropertyTypeEnum.OFFICETEL: HousingType.OFFICETEL,
    PropertyTypeEnum.VILLA: HousingType.VILLA,
    PropertyTypeEnum.DETACHED: HousingType.DETACHED,
    PropertyTypeEnum.DAGAGU: HousingType.DAGAGU,
}


# ────────────────────────────────────────────────────────────────
# 헬퍼 함수
# ────────────────────────────────────────────────────────────────


def _is_metropolitan(address: str) -> bool:
    """주소가 수도권인지 판정한다."""
    for region in METROPOLITAN_AREA:
        if address.startswith(region):
            return True
    return False


def _get_deposit_limit(is_metropolitan: bool) -> int:
    """지역에 따른 전세보증금 한도를 반환한다."""
    return DEPOSIT_LIMIT_METROPOLITAN if is_metropolitan else DEPOSIT_LIMIT_OTHER


def _property_to_housing(property_type: PropertyTypeEnum) -> HousingType:
    """PropertyTypeEnum을 HousingType으로 변환한다."""
    return PROPERTY_TO_HOUSING.get(property_type, HousingType.VILLA)


def _format_krw(amount: int) -> str:
    """금액을 '(X억) Y만원' 형식으로 포맷한다.

    억 단위는 값이 있을 때만 표기, 만 단위는 잔여값이 있을 때 천단위 구분자로 표기.
    예:
        550,000,000 → "5억 5,000만원"
        700,000,000 →  "7억원"
        90,000,000 → "9,000만원"
    """
    eok = amount // 100_000_000
    man = (amount % 100_000_000) // 10_000
    if eok > 0 and man > 0:
        return f"{eok}억 {man:,}만원"
    if eok > 0:
        return f"{eok}억원"
    return f"{man:,}만원"


# ────────────────────────────────────────────────────────────────
# 메인 서비스 함수
# ────────────────────────────────────────────────────────────────


async def analyze_insurance_eligibility(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    redis: Redis,
    http_client: httpx.AsyncClient | None = None,
    senior_claim_amount: int | None = None,
) -> InsuranceAnalysisData:
    """보증보험 가입 가능 여부를 판정한다.

    Args:
        db: DB 세션
        nest_id: 분석 대상 둥지 ID
        user_id: 요청 사용자 ID (권한 검증용)
        http_client: HTTP 클라이언트 (시세 조회용, None이면 시세 기반 체크 스킵)
        senior_claim_amount: 선순위 임차인 보증금 (다가구용, 선택적)

    Returns:
        InsuranceAnalysisData: 가입 가능 여부 및 미충족 사유

    Raises:
        NestNotFoundException: 둥지를 찾을 수 없는 경우
        NestPermissionException: 권한이 없는 경우
        InsuranceCooldownException: 같은 둥지에 30분 내 재요청한 경우
        InsuranceUserRateLimitException: 유저의 시간당 요청 횟수 초과 (10회)
    """
    # 1. Nest 조회
    stmt = (
        select(Nest).options(joinedload(Nest.property_type)).where(Nest.id == nest_id)
    )
    result = await db.execute(stmt)
    nest = result.scalar_one_or_none()

    if nest is None:
        raise NestNotFoundException()

    if nest.user_id != user_id:
        raise NestPermissionException()

    # 같은 둥지 30분 쿨다운 (Redis) — SET NX EX로 원자적 처리 (TOCTOU 방지)
    cooldown_key = f"insurance:cooldown:nest:{nest_id}"
    is_new = await redis.set(cooldown_key, 1, nx=True, ex=1800)
    if not is_new:
        raise InsuranceCooldownException()

    # 유저당 1시간 10회 rate limit (Redis) — INCR 먼저 후 체크 (원자적, TOCTOU 방지)
    rate_key = f"insurance:rate:user:{user_id}"
    count = await redis.incr(rate_key)
    if count == 1:
        await redis.expire(rate_key, 3600)
    if count > 10:
        # rate limit 초과: 본 nest 의 cooldown 은 해제하여 사용자가 1시간 뒤 재시도할 때
        # cooldown 잔여로 추가 차단되지 않도록 한다.
        await redis.delete(cooldown_key)
        raise InsuranceUserRateLimitException()

    # 분석 본체. 외부 API/DB 실패 시 cooldown 해제하여 즉시 재시도 가능하게 함.
    try:
        return await _do_insurance_analysis(
            db=db,
            http_client=http_client,
            nest=nest,
            nest_id=nest_id,
            senior_claim_amount=senior_claim_amount,
        )
    except Exception:
        await redis.delete(cooldown_key)
        raise


async def _do_insurance_analysis(
    *,
    db: AsyncSession,
    http_client: httpx.AsyncClient | None,
    nest: Nest,
    nest_id: uuid.UUID,
    senior_claim_amount: int | None,
) -> InsuranceAnalysisData:
    """analyze_insurance_eligibility 의 본 분석 로직.

    cooldown/rate-limit 이후 실행되며, 어떤 예외가 발생하든 호출자가 cooldown 을 해제한다.
    """
    # 2. 기본 정보 추출
    deposit = nest.deposit
    address = nest.address_road
    property_type = nest.property_type.code
    is_metro = _is_metropolitan(address)
    deposit_limit = _get_deposit_limit(is_metro)
    is_violation = nest.is_violation_building
    exclusive_area = nest.exclusive_area

    # 3. 시세 조회 (http_client가 제공된 경우)
    estimated_price: int | None = None
    price_result = None
    if http_client is not None:
        # 다가구/단독은 전용면적 0으로 처리
        area_for_query = exclusive_area or 0.0

        # Juso API로 주소 정규화 (PNU/법정동코드 등 채우기)
        settings = get_settings()
        juso_client = JusoClient(
            http_client,
            api_key=settings.JUSO_API_KEY,
            coord_api_key=settings.COORD_API_KEY or None,
        )
        resolved_address = None
        try:
            resolved_address = await juso_client.resolve(
                address,
                include_coord=False,
            )
        except AddressResolutionError as e:
            logger.warning(
                "[INSURANCE] 주소 정규화 실패: nest=%s, address=%s, reason=%s",
                nest_id,
                address,
                e.reason,
            )

        if resolved_address is not None:
            query = EnrichedPriceQuery(
                address=resolved_address,
                housing_type=_property_to_housing(property_type),
                exclusive_area=area_for_query,
                floor=None,
                dong=None,
                ho=None,
                deposit=deposit,
                completion_date=None,
            )

            try:
                price_result = await get_price(db, http_client, query)
                if price_result and price_result.price > 0:
                    estimated_price = price_result.price
                    logger.info(
                        "[INSURANCE] 시세 조회 성공: nest=%s, price=%d, source=%s",
                        nest_id,
                        estimated_price,
                        price_result.source,
                    )
            except Exception as e:
                logger.warning(
                    "[INSURANCE] 시세 조회 실패: nest=%s, error=%s",
                    nest_id,
                    str(e),
                )

    # 4. 등기부등본 OCR 데이터 조회
    file_stmt = (
        select(File)
        .where(File.nest_id == nest_id)
        .where(File.document_type == DocumentTypeEnum.REGISTRY)
        .where(File.ocr_text.isnot(None))
        .order_by(File.created_at.desc())
        .limit(1)
    )
    file_result = await db.execute(file_stmt)
    registry_file = file_result.scalar_one_or_none()

    ocr_data: dict[str, Any] | None = None
    if registry_file:
        ocr_data = registry_file.ocr_text

    # 5. OCR 파싱
    ocr_result = parse_ocr_for_insurance(ocr_data)
    has_ocr_data = ocr_result["has_ocr_data"]
    mortgage_total = ocr_result["mortgage_total"]
    tenant_deposit_total = ocr_result.get("tenant_deposit_total", 0)
    has_rights_infringement = ocr_result["has_rights_infringement"]
    rights_details = ocr_result["rights_infringement_details"]

    # 6. 선순위채권 합계 (근저당 + OCR에서 추출한 임차권등기 + 다가구 선순위 임차인)
    # - mortgage_total: 을구 근저당 채권최고액
    # - tenant_deposit_total: 을구 주택임차권 보증금 (임차권등기명령)
    # - senior_claim_amount: 다가구 선순위 임차인 (사용자 입력)
    senior_tenant = senior_claim_amount or 0
    prior_lien_total = mortgage_total + tenant_deposit_total + senior_tenant

    # 7. 비율 계산
    prior_lien_ratio: float | None = None
    collateral_ratio: float | None = None

    if estimated_price and estimated_price > 0:
        prior_lien_ratio = (prior_lien_total / estimated_price) * 100
        collateral_ratio = ((prior_lien_total + deposit) / estimated_price) * 100

    # 8. 미충족 사유 체크
    reasons: list[IneligibleReasonData] = []
    warnings: list[str] = []
    # 판정 보류(PENDING) 트리거 사유 개수. 정보성 안내(다가구 선순위임차인 등)는
    # warnings에는 담되 이 카운터에는 포함하지 않는다.
    pending_reasons_count = 0

    # 8-1. 전세보증금 한도
    if deposit > deposit_limit:
        region_name = "수도권" if is_metro else "기타 지역"
        reasons.append(
            IneligibleReasonData(
                code="DEPOSIT_LIMIT_EXCEEDED",
                message=f"전세보증금({_format_krw(deposit)})이 {region_name} 한도({_format_krw(deposit_limit)})를 초과합니다.",
            )
        )

    # 8-2. 담보인정비율 (시세 있을 때만)
    if collateral_ratio is not None and collateral_ratio > COLLATERAL_RATIO_LIMIT_PCT:
        reasons.append(
            IneligibleReasonData(
                code="COLLATERAL_RATIO_EXCEEDED",
                message=f"담보인정비율({collateral_ratio:.1f}%)이 {COLLATERAL_RATIO_LIMIT_PCT:g}%를 초과합니다.",
            )
        )

    # 8-3. 선순위채권 비율 (시세 있을 때만)
    #   - 판정 범위: OCR(근저당+임차권) + 다가구 선순위임차인 합산 (HUG 60% 기준 준수)
    #   - 사유 코드 MORTGAGE_EXCEEDED 는 ERD 규약. 다가구 선순위임차인 존재 자체는
    #     사유가 아닌 warnings 로 별도 안내 (아래 8-6).
    if prior_lien_ratio is not None and prior_lien_ratio > PRIOR_LIEN_RATIO_LIMIT_PCT:
        reasons.append(
            IneligibleReasonData(
                code="MORTGAGE_EXCEEDED",
                message=f"선순위채권비율({prior_lien_ratio:.1f}%)이 {PRIOR_LIEN_RATIO_LIMIT_PCT:g}%를 초과합니다.",
            )
        )

    # 8-4. 위반건축물 (아파트 제외)
    if is_violation and property_type != PropertyTypeEnum.APARTMENT:
        reasons.append(
            IneligibleReasonData(
                code="ILLEGAL_BUILDING",
                message="건축물대장상 위반건축물로 등재되어 있습니다.",
            )
        )

    # 8-5. 권리침해
    if has_rights_infringement:
        details_str = ", ".join(rights_details)
        reasons.append(
            IneligibleReasonData(
                code="RIGHTS_INFRINGEMENT",
                message=f"등기부등본에 권리침해 사항({details_str})이 있습니다.",
            )
        )

    # 8-6. 다가구 선순위임차인 존재 — HUG 요건은 아니지만 배당순위 리스크 안내
    if property_type == PropertyTypeEnum.DAGAGU and senior_tenant > 0:
        warnings.append(
            f"선순위 임차인 보증금 {_format_krw(senior_tenant)}이 존재합니다. "
            "경매 시 배당 순위가 후순위로 밀릴 수 있습니다."
        )

    # 8-7. 경고 사항 수집 (판정 보류 조건 — pending_reasons_count 증가)
    if not has_ocr_data:
        warnings.append(
            "등기부등본 OCR 데이터가 없어 권리관계(근저당, 압류 등) 검증이 완료되지 않았습니다."
        )
        pending_reasons_count += 1

    if estimated_price is None:
        warnings.append(
            "시세 정보가 없어 담보인정비율 및 선순위채권비율 검증이 완료되지 않았습니다."
        )
        pending_reasons_count += 1

    # 8-8. 위반건축물 정보 미확인 경고 (아파트 제외, 건축물대장 OCR 미구현)
    if is_violation is None and property_type != PropertyTypeEnum.APARTMENT:
        warnings.append(
            "건축물대장 정보가 없어 위반건축물 여부 검증이 완료되지 않았습니다."
        )
        pending_reasons_count += 1

    # 9. 최종 판정
    # - 미충족 사유가 있으면 → INELIGIBLE
    # - 판정 보류 사유가 있으면 (시세/OCR 부재 등) → PENDING
    #   (8-6 정보성 안내는 PENDING 유발 대상이 아님)
    # - 모두 충족하면 → ELIGIBLE
    if len(reasons) > 0:
        status = InsuranceStatusEnum.INELIGIBLE
        eligible: bool | None = False
    elif pending_reasons_count > 0:
        status = InsuranceStatusEnum.PENDING
        eligible = None  # 판정 보류
    else:
        status = InsuranceStatusEnum.ELIGIBLE
        eligible = True

    # 10. 결과 생성
    analysis = InsuranceAnalysisDetail(
        deposit=deposit,
        estimated_price=estimated_price,
        region="수도권" if is_metro else "기타",
        deposit_limit=deposit_limit,
        prior_lien_total=prior_lien_total,
        prior_lien_ratio=(
            round(prior_lien_ratio, 2) if prior_lien_ratio is not None else None
        ),
        collateral_ratio=(
            round(collateral_ratio, 2) if collateral_ratio is not None else None
        ),
        is_violation_building=is_violation,
        has_ocr_data=has_ocr_data,
        has_rights_infringement=has_rights_infringement,
        rights_infringement_details=rights_details,
    )

    logger.info(
        "[INSURANCE] 가입 가능 여부 판정: nest=%s, status=%s, reasons=%d, warnings=%d",
        nest_id,
        status.value,
        len(reasons),
        len(warnings),
    )

    # PENDING 감사 로그: 시세/OCR/위반건축물 등 입력 부재로 판정 보류된 경우 별도 추적.
    # estimated_price 가 None이면 save_report 호출 자체가 불가하므로(ERD NOT NULL),
    # PENDING 케이스는 로그 기반 감사 트레일이 유일한 운영 가시성이다.
    if status == InsuranceStatusEnum.PENDING:
        logger.warning(
            "[INSURANCE_PENDING] nest=%s user_id=%s missing_price=%s missing_ocr=%s "
            "missing_violation=%s pending_reasons=%d",
            nest_id,
            nest.user_id,
            estimated_price is None,
            not has_ocr_data,
            (is_violation is None and property_type != PropertyTypeEnum.APARTMENT),
            pending_reasons_count,
        )

    # 11. UnderwaterRiskReport 저장 (시세가 있을 때만 — 미검증 상태는 저장 불가)
    if estimated_price is not None and price_result is not None:
        gap_amount = estimated_price - deposit
        gap_ratio_value = (
            ((estimated_price - deposit) / estimated_price * 100)
            if estimated_price > 0
            else 0.0
        )
        # risk_level은 ERD 정의에 따라 gap_ratio(%) 기반으로 판정
        risk_level = calculate_risk_level(gap_ratio_value)

        ineligible_payload: dict | None = None
        if reasons:
            ineligible_payload = {
                "reasons": [{"code": r.code, "message": r.message} for r in reasons]
            }

        await save_report(
            db,
            nest_id=nest_id,
            housing_type=property_type,
            address_road=address,
            deposit=deposit,
            rent=nest.rent,
            estimated_price=estimated_price,
            price_source=price_result.source,
            price_rank_used=price_result.rank,
            gap_amount=gap_amount,
            gap_ratio=round(gap_ratio_value, 2),
            risk_level=risk_level,
            risk_description=None,
            insurance_eligible=eligible,
            insurance_ineligible_reasons=ineligible_payload,
        )
        logger.info(
            "[INSURANCE] 리포트 저장: nest=%s, risk_level=%s, eligible=%s",
            nest_id,
            risk_level.value,
            eligible,
        )

    return InsuranceAnalysisData(
        status=status,
        eligible=eligible,
        ineligible_reasons=reasons,
        warnings=warnings,
        analysis=analysis,
    )


async def get_latest_insurance_analysis(
    *,
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> InsuranceReportData | None:
    """저장된 보증보험 분석 결과(최신 1건)를 조회한다.

    UnderwaterRiskReport에 보증보험 컬럼(insurance_eligible)이 채워진 row만 의미가 있다.
    한 번도 분석하지 않았거나 깡통 분석만 수행한 둥지의 경우 None을 반환한다.
    """
    nest = await db.scalar(select(Nest).where(Nest.id == nest_id))
    if nest is None:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    report = await get_latest_report(db, nest_id)
    if report is None or report.insurance_eligible is None:
        return None

    raw_reasons = report.insurance_ineligible_reasons
    ineligible_reasons: list[IneligibleReasonData] = []
    if raw_reasons and isinstance(raw_reasons, dict):
        for r in raw_reasons.get("reasons", []):
            code = r.get("code")
            message = r.get("message")
            if code and message:
                ineligible_reasons.append(
                    IneligibleReasonData(code=code, message=message)
                )

    return InsuranceReportData(
        eligible=report.insurance_eligible,
        ineligible_reasons=ineligible_reasons,
        is_stale=is_stale(report),
        created_at=report.created_at,
    )
