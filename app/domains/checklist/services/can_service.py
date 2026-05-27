"""깡통전세 위험도 분석 서비스.

Nest(둥지) 정보와 시세, 등기부등본 OCR을 종합해 깡통전세 위험도를 판정한다.
진입점은 analyze_underwater_risk()이며, 저장된 결과 조회는
get_latest_risk_analysis()를 쓴다.

══════════════════════════════════════════════════════════════════
■ 왜 두 개의 지표를 쓰는가 (gap_ratio vs risk_ratio) — 핵심 설계
══════════════════════════════════════════════════════════════════
깡통전세의 본질은 "전세보증금이 매매시세 대비 과도한 갭투자 매물"이다.
그래서 위험등급(risk_level)은 보증금 단독 기준인 gap_ratio로만 판정한다.
선순위채권(근저당·임차권 등)까지 더한 risk_ratio는 등급 산정에 쓰지 않고
'참고 지표'로만 노출한다. 이유는 두 가지:

  1) 역할 분리 — 선순위채권·담보인정비율 검증은 보증보험 서비스
     (insurance_service)가 전담한다. 여기서 등급에 또 반영하면 두 서비스가
     같은 축으로 중복 판정하게 된다.
  2) 정의 충실 — 사용자에게는 우선 "깡통율"(gap_ratio)만 보여 준다. 다만
     임차권·기타 채무가 과도한 경우 한 번 더 경고하기 위해, 선순위 포함
     결합비율(risk_ratio)을 참고용으로 덧붙인다.

이 분리 때문에 _generate_risk_description()은 두 비율을 한 문장에 묶지
않는다("X%로 [등급]"으로 묶으면 사용자가 결합비율을 등급 근거로 오인). 등급
문장은 deposit/시세 비율로, 결합비율은 별도 참고 문장으로 분리해 표현한다.

지표 정의:
    gap_ratio  = (시세 - 보증금) / 시세 × 100 (%)   ← risk_level 판정 기준
    risk_ratio = (선순위채권 + 보증금) / 시세         ← 참고 지표(선순위 포함)
    선순위채권 = 등기부 OCR(근저당 + 임차권) + 다가구 선순위임차인(사용자 입력)

══════════════════════════════════════════════════════════════════
■ 위험 등급 판정 (gap_ratio 기준)
══════════════════════════════════════════════════════════════════
    - SAFE:     gap_ratio >= 30
    - CAUTION:  20 <= gap_ratio < 30
    - DANGER:    0 < gap_ratio < 20
    - CRITICAL: gap_ratio <= 0   (시세 ≤ 보증금, 실질적 깡통전세)

경계값 30/20/0은 공식 규정값이 아니라 내부 기준이다. 집품 등 공개 시세
서비스·전세가율 자료를 참고해 팀이 설정했다(고정 법령 근거 아님 — 변경 시
report_storage.calculate_risk_level과 함께 조정). 등급 판정은 단일 소스로
report_storage.calculate_risk_level(gap_ratio)를 사용한다(보증보험과 공유).

══════════════════════════════════════════════════════════════════
■ 결합비율 역산 가이드 (다가구 + 선순위 미입력 시에만)
══════════════════════════════════════════════════════════════════
선순위채권을 모르는 다가구는 "선순위가 얼마 이하여야 안전한가"를 역산해
안내한다(_calculate_thresholds). 결합비율((선순위+보증금)/시세) 경계에
도달하는 선순위채권 한도:

    선순위채권 한도 = 시세 × 경계비율 - 보증금
    COMBINED_RATIO_SAFE / CAUTION / DANGER = 0.7 / 0.8 / 0.9  (내부 기준, 집품 등 참고)

한도가 음수면(=보증금만으로 이미 경계 초과) 0으로 잘라내고 "보증금만으로도
70% 초과" 메시지로 대체한다. 이 70/80/90%는 risk_level(gap_ratio)과 무관한
별개의 보조 지표이며, 다가구이면서 senior_claim_amount가 None일 때만 생성된다.

※ senior_claim_amount(선순위임차인)를 '다가구만' 받는 이유:
  다가구주택은 건물 전체가 하나의 단독 등기(호별 구분등기 없음)라, 먼저
  입주한 임차인들의 보증금이 등기부등본에 드러나지 않는다. 이들이 선순위가
  되므로 신규 임차인은 그 합계를 수동 입력해야 한다. 반면 집합건물
  (아파트·오피스텔·빌라)은 호별로 구분등기되어 각 호실이 독립 등기부를
  가지므로 같은 호실에 선순위 임차인이 누적되지 않는다 → 입력 불필요.
  (값이 전달되면 다가구가 아니어도 prior_lien_total 합산에는 더해진다.
   다만 역산 가이드는 다가구 한정.)

══════════════════════════════════════════════════════════════════
■ 처리 흐름 (analyze_underwater_risk → _do_analysis)
══════════════════════════════════════════════════════════════════
 1. Nest 조회 + 소유자 권한 검증 (NestNotFound / NestPermission)
 2. 주택유형 → HousingType 매핑, 다가구 여부 판별
 3. 전용면적 검증: 집합건물은 필수(없으면 MissingExclusiveAreaException),
    다가구·단독은 면제하고 0.0으로 처리(시세는 다른 기준으로 조회).
    → rate limit/쿨다운 set 전에 수행하는 cheap validation.
 4. 같은 둥지 30분 쿨다운: Redis SET NX EX(1800s). 원자적이라 TOCTOU 없음.
 5. 유저당 1시간 10회 rate limit: Redis INCR 후 체크. 초과 시 본 nest 쿨다운을
    해제(1시간 뒤 재시도가 쿨다운 잔여로 또 막히지 않게).
 6. _do_analysis 본체 — 예외 발생 시 호출자가 쿨다운 해제(즉시 재시도 허용):
    6-1. JusoClient.resolve로 주소 정규화(PNU/법정동코드 채움). 실패 시
         AddressResolutionError → PriceNotFoundException.
    6-2. get_price()로 시세 조회(price 도메인 Waterfall). price<=0 또는
         requires_manual_input(Fallback)이면 PriceNotFoundException.
    6-3. 선순위채권 추출 — 등기부등본(REGISTRY) 파일 중 ocr_text가 있는 최신
         1건을 created_at desc로 골라 parse_ocr_for_insurance()로 파싱한다.
             ocr_prior_lien = 근저당 채권최고액 합계(mortgage_total)
                              + 주택임차권 보증금 합계(tenant_deposit_total)
         「OCR이 없으면 선순위 0으로 간주」의 구체적 동작:
           · 업로드된 등기부 OCR이 없으면 query 결과가 없어 입력이 None →
             parse가 mortgage_total=0, tenant_deposit_total=0,
             has_ocr_data=False를 반환 → ocr_prior_lien = 0.
           · OCR은 있으나 갑구/을구에 추출할 채권이 없을 때도 0이 된다.
             can_service는 이 두 경우(미업로드 vs 채권 없음)를 구분하지 않고
             모두 선순위 0으로 본다.
           · 영향 범위 — 선순위 0 가정은 risk_ratio(참고 지표)와 결합비율
             설명에만 영향을 준다. risk_level은 gap_ratio 기반이라 선순위와
             무관하므로 등급 자체는 그대로 유효하다. 즉 OCR 누락은 "분석 차단"이
             아니라 "참고 지표의 과소 추정"이다. 또한 prior_lien_total이 0이면
             _generate_risk_description의 '선순위 포함 결합비율' 문장 자체가
             생략된다(보증금 단독 등급 문장만 남음).
           · 미업로드/미분석(has_ocr_data=False)인 경우 warnings에 "등기부등본
             분석 미실시 — 참고 지표가 부정확할 수 있으니 분석 후 재확인"
             안내를 추가한다(6단계). 반면 OCR은 있으나 채권이 없는 경우
             (has_ocr_data=True, 합계 0)는 분석 완료로 보아 경고하지 않는다.
    6-3. 등기부(REGISTRY) 최신 OCR 1건 파싱 → 근저당+임차권 = ocr_prior_lien.
         OCR이 없으면 선순위 0으로 간주(누락이지 차단 아님).
    6-4. gap_ratio / risk_ratio 계산, 등급 판정, 설명 문구 생성.
         estimated_price<=0 방어: risk_ratio=1.0, gap_ratio=0.0.
    6-5. 다가구 & 선순위 미입력 시 역산 가이드(threshold) 생성.
    6-6. 최신 InsuranceReport 연동(아래) 후 UnderwaterRiskReport append-only 저장.

rate limit(30분/10회)의 의도: ① 대량·자동 요청 방지 ② 외부 API(주소·시세)
과다 호출 방지 ③ 시세 변동이 느려 단기 재조회 실익이 적음.

══════════════════════════════════════════════════════════════════
■ 보증보험 결과 연동 / 저장
══════════════════════════════════════════════════════════════════
깡통전세 분석은 보증보험 판정을 새로 수행하지 않고, 최신 리포트에 저장된
insurance_eligible/사유를 가져와 함께 노출한다. 단 최신 리포트가
REPORT_STALE_DAYS(7일)를 넘겼으면 값을 끌어오지 않고 "재확인 필요" 경고만
warnings에 남긴다. ineligible 사유는 JSON(dict)의 reasons[].message에서 추출.

UnderwaterRiskReport는 nest당 unique 제약 없이 append-only로 쌓이며,
get_latest_risk_analysis()는 분석을 새로 돌리지 않고 최신 1건만 반환한다
(한 번도 분석한 적 없으면 None).
"""

from __future__ import annotations

import logging
import uuid

import httpx
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload
from sqlalchemy import select

from app.core.config import get_settings
from app.domains.checklist.schemas import (
    RiskAnalysisData,
    RiskInputsData,
    RiskReportData,
    RiskThresholdData,
)
from app.domains.checklist.services.ocr_parser import parse_ocr_for_insurance
from app.domains.checklist.services.report_storage import (
    REPORT_STALE_DAYS,
    calculate_risk_level as _calculate_risk_level,
    get_latest_report,
    is_stale,
    save_report,
)
from app.domains.price.clients.juso_client import JusoClient
from app.domains.price.enums import HousingType
from app.domains.price.exceptions import AddressResolutionError
from app.domains.price.schemas import EnrichedPriceQuery
from app.domains.price.service import get_price
from app.models.analysis import File
from app.models.enums import DocumentTypeEnum, PropertyTypeEnum, RiskLevelEnum
from app.models.nest import Nest

logger = logging.getLogger("checklist.can_service")

# ────────────────────────────────────────────────────────────────
# 결합비율((선순위+보증금)/시세) 임계값 — _calculate_thresholds 전용.
# risk_level 판정은 report_storage.calculate_risk_level(gap_ratio) 사용.
# 아래 상수는 "선순위채권 미입력 시 역산 가이드" 생성에만 쓰인다.
# ────────────────────────────────────────────────────────────────

COMBINED_RATIO_SAFE: float = 0.7
COMBINED_RATIO_CAUTION: float = 0.8
COMBINED_RATIO_DANGER: float = 0.9


# ────────────────────────────────────────────────────────────────
# PropertyTypeEnum → HousingType 매핑
# ────────────────────────────────────────────────────────────────

PROPERTY_TO_HOUSING: dict[PropertyTypeEnum, HousingType] = {
    PropertyTypeEnum.APARTMENT: HousingType.APARTMENT,
    PropertyTypeEnum.OFFICETEL: HousingType.OFFICETEL,
    PropertyTypeEnum.VILLA: HousingType.VILLA,
    PropertyTypeEnum.DETACHED: HousingType.DETACHED,
    PropertyTypeEnum.DAGAGU: HousingType.DAGAGU,
}


def _property_to_housing(property_type: PropertyTypeEnum) -> HousingType:
    """PropertyTypeEnum을 HousingType으로 변환한다."""
    return PROPERTY_TO_HOUSING.get(property_type, HousingType.VILLA)


def _is_dagagu(property_type: PropertyTypeEnum) -> bool:
    """다가구 주택인지 확인한다."""
    return property_type == PropertyTypeEnum.DAGAGU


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
# 위험 등급 설명
# ────────────────────────────────────────────────────────────────


def _generate_risk_description(
    risk_level: RiskLevelEnum,
    risk_ratio: float,
    deposit: int,
    estimated_price: int,
    prior_lien_total: int,
) -> str:
    """위험 등급에 따른 설명 문구를 생성한다.

    등급은 ERD 정의에 따라 보증금 단독 기준(gap_ratio)으로 산정되며,
    선순위채권은 결합비율(참고 지표)에만 포함된다. 두 비율을 같은 문장에서
    "X%로 [등급]"으로 묶으면 사용자가 결합비율을 등급 근거로 오인할 수 있어
    두 지표를 분리해 표현한다.

    prior_lien_total: 등기부 OCR 근저당+임차권 + 다가구 선순위임차인(사용자 입력) 합계.
    """
    ratio_percent = risk_ratio * 100
    deposit_ratio = (deposit / estimated_price) * 100 if estimated_price > 0 else 0

    level_desc = {
        RiskLevelEnum.SAFE: "안전",
        RiskLevelEnum.CAUTION: "주의",
        RiskLevelEnum.DANGER: "위험",
        RiskLevelEnum.CRITICAL: "심각",
    }

    desc = level_desc.get(risk_level, "알수없음")

    base = (
        f"보증금({_format_krw(deposit)})이 시세({_format_krw(estimated_price)})의 "
        f"{deposit_ratio:.1f}%로 [{desc}] 수준입니다."
    )

    if prior_lien_total > 0:
        return (
            f"{base} 선순위채권({_format_krw(prior_lien_total)})을 포함한 결합비율은 "
            f"{ratio_percent:.1f}%입니다(참고 지표)."
        )
    return base


def _calculate_thresholds(
    estimated_price: int,
    deposit: int,
) -> RiskThresholdData:
    """선순위채권 미입력 시 결합비율 역산 가이드를 계산한다.

    각 결합비율((선순위+보증금)/시세) 경계에 도달하는 선순위채권 한도:
        선순위채권 = 시세 × 경계비율 - 보증금

    ※ risk_level(ERD: gap_ratio 기반)과는 별개의 보조 지표이다.
    """
    safe_max = int(estimated_price * COMBINED_RATIO_SAFE - deposit)
    caution_max = int(estimated_price * COMBINED_RATIO_CAUTION - deposit)
    danger_max = int(estimated_price * COMBINED_RATIO_DANGER - deposit)

    # 음수면 0으로 처리
    safe_max = max(0, safe_max)
    caution_max = max(0, caution_max)
    danger_max = max(0, danger_max)

    if safe_max > 0:
        message = (
            f"선순위채권이 {_format_krw(safe_max)} 이하면 (선순위+보증금)/시세 70% 이내, "
            f"{_format_krw(caution_max)} 초과 시 80%를 넘습니다."
        )
    else:
        message = "보증금만으로도 시세의 70%를 초과합니다. 선순위채권이 있으면 결합비율이 더 커집니다."

    return RiskThresholdData(
        safe_threshold=safe_max,
        caution_threshold=caution_max,
        danger_threshold=danger_max,
        message=message,
    )


# ────────────────────────────────────────────────────────────────
# 메인 서비스 함수
# ────────────────────────────────────────────────────────────────


async def analyze_underwater_risk(
    db: AsyncSession,
    http_client: httpx.AsyncClient,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
    redis: Redis,
    senior_claim_amount: int | None = None,
) -> RiskAnalysisData:
    """깡통전세 위험도를 분석한다.

    Args:
        db: DB 세션
        http_client: HTTP 클라이언트
        nest_id: 분석 대상 둥지 ID
        user_id: 요청 사용자 ID (권한 검증용)
        senior_claim_amount: 선순위채권 (다가구만, 선택적)

    Returns:
        RiskAnalysisData: 위험도 분석 결과

    Raises:
        NestNotFoundException: 둥지를 찾을 수 없는 경우
        NestPermissionException: 권한이 없는 경우
        PriceNotFoundException: 시세를 조회할 수 없는 경우
        MissingExclusiveAreaException: 전용면적이 없는 경우 (집합건물)
        RiskCooldownException: 같은 둥지에 30분 내 재요청한 경우
        RiskUserRateLimitException: 유저의 시간당 요청 횟수 초과 (10회)
    """
    # NOTE: 순환 참조(circular import) 회피를 위해 함수 내부에서 import
    # - checklist.exceptions는 이 모듈을 참조할 수 있음
    # - nest.exceptions는 Nest 모델과 관련된 의존성 체인 때문
    from app.domains.checklist.exceptions import (
        MissingExclusiveAreaException,
        RiskCooldownException,
        RiskUserRateLimitException,
    )
    from app.domains.nest.exceptions import (
        NestNotFoundException,
        NestPermissionException,
    )

    # 1. Nest 조회 (property_type 포함)
    stmt = (
        select(Nest).options(joinedload(Nest.property_type)).where(Nest.id == nest_id)
    )
    result = await db.execute(stmt)
    nest = result.scalar_one_or_none()

    if nest is None:
        raise NestNotFoundException()

    if nest.user_id != user_id:
        raise NestPermissionException()

    # 2. 주택 유형 확인 (cheap — DB read만)
    property_type = nest.property_type.code
    housing_type = _property_to_housing(property_type)
    is_dagagu = _is_dagagu(property_type)

    # 3. 전용면적 확인 (다가구/단독 제외) — 쿨다운/레이트리밋 set 전에 cheap validation
    exclusive_area = nest.exclusive_area
    if exclusive_area is None and property_type not in (
        PropertyTypeEnum.DAGAGU,
        PropertyTypeEnum.DETACHED,
    ):
        raise MissingExclusiveAreaException(nest_id)

    # 다가구/단독은 전용면적 0으로 처리 (시세 조회 시 다른 기준 사용)
    if exclusive_area is None:
        exclusive_area = 0.0

    # 4. 같은 둥지 30분 쿨다운 (Redis) — SET NX EX로 원자적 처리 (TOCTOU 방지)
    #    권한/전용면적 등 cheap 검증 통과 후 set: 입력 오류로 인한 사용자 락아웃 방지.
    cooldown_key = f"risk:cooldown:nest:{nest_id}"
    is_new = await redis.set(cooldown_key, 1, nx=True, ex=1800)
    if not is_new:
        raise RiskCooldownException()

    # 5. 유저당 1시간 10회 rate limit (Redis) — INCR 먼저 후 체크 (원자적, TOCTOU 방지)
    rate_key = f"risk:rate:user:{user_id}"
    count = await redis.incr(rate_key)
    if count == 1:
        await redis.expire(rate_key, 3600)
    if count > 10:
        # rate limit 초과: 본 nest 의 cooldown 은 해제하여 사용자가 1시간 뒤 재시도할 때
        # cooldown 잔여로 추가 차단되지 않도록 한다.
        await redis.delete(cooldown_key)
        raise RiskUserRateLimitException()

    # 6. 분석 본체 호출. 외부 API/DB 실패 시 cooldown 을 해제하여 즉시 재시도 가능하게 함.
    try:
        return await _do_analysis(
            db=db,
            http_client=http_client,
            nest=nest,
            nest_id=nest_id,
            property_type=property_type,
            housing_type=housing_type,
            is_dagagu=is_dagagu,
            exclusive_area=exclusive_area,
            senior_claim_amount=senior_claim_amount,
        )
    except Exception:
        await redis.delete(cooldown_key)
        raise


async def _do_analysis(
    *,
    db: AsyncSession,
    http_client: httpx.AsyncClient,
    nest: Nest,
    nest_id: uuid.UUID,
    property_type: PropertyTypeEnum,
    housing_type: HousingType,
    is_dagagu: bool,
    exclusive_area: float,
    senior_claim_amount: int | None,
) -> RiskAnalysisData:
    """analyze_underwater_risk 의 본 분석 로직.

    cooldown/rate-limit 이후 실행되며, 어떤 예외가 발생하든 호출자가 cooldown 을 해제한다.
    """
    # 순환 참조 회피
    from app.domains.checklist.exceptions import PriceNotFoundException

    # 1. 시세 조회 - Juso API로 주소 정규화 (PNU/법정동코드 등 채우기)
    settings = get_settings()
    juso_client = JusoClient(
        http_client,
        api_key=settings.JUSO_API_KEY,
        coord_api_key=settings.COORD_API_KEY or None,
    )
    try:
        resolved_address = await juso_client.resolve(
            nest.address_road,
            include_coord=False,
        )
    except AddressResolutionError as e:
        logger.warning(
            "[CAN] 주소 정규화 실패: nest=%s, address=%s, reason=%s",
            nest_id,
            nest.address_road,
            e.reason,
        )
        raise PriceNotFoundException(
            nest_id, "주소 정규화에 실패하여 시세를 조회할 수 없습니다."
        )

    query = EnrichedPriceQuery(
        address=resolved_address,
        housing_type=housing_type,
        exclusive_area=exclusive_area,
        floor=None,
        dong=None,
        ho=None,
        deposit=nest.deposit,
        completion_date=None,
    )

    price_result = await get_price(db, http_client, query)

    if price_result is None or price_result.price <= 0:
        # Fallback인 경우도 포함
        if price_result and price_result.requires_manual_input:
            raise PriceNotFoundException(
                nest_id, "시세 자동 조회 실패. 수동 입력이 필요합니다."
            )
        raise PriceNotFoundException(nest_id)

    estimated_price = price_result.price
    price_source = price_result.source
    price_rank = price_result.rank

    # 2. 등기부등본 OCR 데이터에서 선순위채권 추출 (근저당 + 임차권)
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
    ocr_data = registry_file.ocr_text if registry_file else None
    ocr_parsed = parse_ocr_for_insurance(ocr_data)
    ocr_prior_lien = ocr_parsed["mortgage_total"] + ocr_parsed.get(
        "tenant_deposit_total", 0
    )
    # 등기부 OCR 자체가 없으면(미업로드/미분석) has_ocr_data=False.
    # 선순위는 0으로 간주해 분석은 계속하되, 참고 지표(risk_ratio)가 부정확할
    # 수 있음을 warnings로 안내한다(아래 6단계). OCR은 있으나 채권이 없는
    # 경우(has_ocr_data=True, 합계 0)는 분석 완료로 보아 경고하지 않는다.
    registry_analyzed = bool(ocr_parsed.get("has_ocr_data", False))

    # 3. 위험도 계산
    # 선순위채권 = 등기부 OCR(근저당+임차권) + 다가구 선순위임차인(사용자 입력)
    deposit = nest.deposit
    senior_tenant = senior_claim_amount if senior_claim_amount is not None else 0
    prior_lien_total = ocr_prior_lien + senior_tenant

    # risk_ratio = (선순위채권 + 보증금) / 시세
    risk_ratio = (
        (prior_lien_total + deposit) / estimated_price if estimated_price > 0 else 1.0
    )

    # gap_ratio = (시세 - 보증금) / 시세 × 100
    gap_ratio = (
        ((estimated_price - deposit) / estimated_price * 100)
        if estimated_price > 0
        else 0.0
    )

    # 4. 위험 등급 판정 — ERD 정의에 따라 gap_ratio(%) 기반
    risk_level = _calculate_risk_level(gap_ratio)
    risk_description = _generate_risk_description(
        risk_level, risk_ratio, deposit, estimated_price, prior_lien_total
    )

    # 5. 선순위채권 미입력 시 역산 (다가구만, 사용자 입력 기준)
    threshold = None
    if is_dagagu and senior_claim_amount is None:
        threshold = _calculate_thresholds(estimated_price, deposit)

    # 6. 최신 InsuranceReport 조회 → insurance_eligible/reasons 연동
    warnings_list: list[str] = []
    insurance_eligible: bool | None = None
    insurance_ineligible_reasons: list[str] | None = None

    # 등기부등본 미분석 시: 선순위 0 가정으로 risk_ratio(참고 지표)가 부정확할
    # 수 있음을 사용자에게 안내한다. 메인 등급(gap_ratio)에는 영향이 없다.
    if not registry_analyzed:
        warnings_list.append(
            "등기부등본 분석이 시행되지 않아 선순위채권을 확인하지 못했습니다. "
            "선순위채권을 반영한 참고 지표가 정확하지 않을 수 있으니, "
            "등기부등본을 분석한 뒤 다시 확인해 주세요."
        )

    latest_report = await get_latest_report(db, nest_id)
    if latest_report is not None and latest_report.insurance_eligible is not None:
        if is_stale(latest_report):
            warnings_list.append(
                f"보증보험 판정 결과가 {REPORT_STALE_DAYS}일 경과했습니다. 재확인이 필요합니다."
            )
        else:
            insurance_eligible = latest_report.insurance_eligible
            raw_reasons = latest_report.insurance_ineligible_reasons
            if raw_reasons and isinstance(raw_reasons, dict):
                reasons_list = raw_reasons.get("reasons", [])
                insurance_ineligible_reasons = [
                    r.get("message", "") for r in reasons_list if r.get("message")
                ]

    # 7. 결과 생성
    inputs = RiskInputsData(
        deposit=deposit,
        exclusive_area=exclusive_area if exclusive_area > 0 else None,
        estimated_price=estimated_price,
        price_source=price_source,
        price_rank=price_rank,
        senior_claim_amount=senior_claim_amount,
    )

    logger.info(
        "[CAN] 위험도 분석 완료: nest=%s, risk_ratio=%.2f, level=%s, prior_lien=%d",
        nest_id,
        risk_ratio,
        risk_level.value,
        prior_lien_total,
    )

    # 8. UnderwaterRiskReport 저장 (append-only)
    await save_report(
        db,
        nest_id=nest_id,
        housing_type=property_type,
        address_road=nest.address_road,
        deposit=deposit,
        rent=nest.rent,
        estimated_price=estimated_price,
        price_source=price_source,
        price_rank_used=price_rank,
        gap_amount=estimated_price - deposit,
        gap_ratio=round(gap_ratio, 2),
        risk_level=risk_level,
        risk_description=risk_description,
        insurance_eligible=insurance_eligible,
        insurance_ineligible_reasons=(
            latest_report.insurance_ineligible_reasons
            if latest_report is not None and insurance_eligible is not None
            else None
        ),
    )

    return RiskAnalysisData(
        inputs=inputs,
        risk_ratio=round(risk_ratio, 4),
        gap_ratio=round(gap_ratio, 2),
        risk_level=risk_level,
        risk_description=risk_description,
        insurance_eligible=insurance_eligible,
        insurance_ineligible_reasons=insurance_ineligible_reasons,
        warnings=warnings_list,
        threshold=threshold,
        formula="(선순위채권 + 보증금) / 시세",
    )


async def get_latest_risk_analysis(
    *,
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> RiskReportData | None:
    """저장된 깡통전세 분석 결과(최신 1건)를 조회한다.

    분석 자체는 새로 수행하지 않고 UnderwaterRiskReport에 저장된 row만 반환한다.
    한 번도 분석하지 않았다면 None.
    """
    from app.domains.nest.exceptions import (
        NestNotFoundException,
        NestPermissionException,
    )

    nest = await db.scalar(select(Nest).where(Nest.id == nest_id))
    if nest is None:
        raise NestNotFoundException()
    if nest.user_id != user_id:
        raise NestPermissionException()

    report = await get_latest_report(db, nest_id)
    if report is None:
        return None

    raw_reasons = report.insurance_ineligible_reasons
    insurance_ineligible_reasons: list[str] | None = None
    if raw_reasons and isinstance(raw_reasons, dict):
        reasons_list = raw_reasons.get("reasons", [])
        insurance_ineligible_reasons = [
            r.get("message", "") for r in reasons_list if r.get("message")
        ]

    return RiskReportData(
        deposit=report.deposit,
        estimated_price=report.estimated_price,
        price_source=report.price_source,
        gap_amount=report.gap_amount,
        gap_ratio=report.gap_ratio,
        risk_level=report.risk_level,
        risk_description=report.risk_description,
        insurance_eligible=report.insurance_eligible,
        insurance_ineligible_reasons=insurance_ineligible_reasons,
        is_stale=is_stale(report),
        created_at=report.created_at,
    )
