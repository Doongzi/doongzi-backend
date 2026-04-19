"""깡통전세 위험도 분석 서비스.

Nest 정보와 시세를 조회하여 깡통전세 위험도를 분석한다.

위험도 공식:
    risk_ratio = (선순위채권 + 보증금) / 시세

위험 등급 판정 기준 (risk_ratio 기준):
    - SAFE:     risk_ratio <= 0.7  (선순위+보증금이 시세의 70% 이하)
    - CAUTION:  0.7 < risk_ratio <= 0.8
    - DANGER:   0.8 < risk_ratio <= 0.9
    - CRITICAL: risk_ratio > 0.9  (깡통전세 위험)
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
    RiskThresholdData,
)
from app.domains.price.clients.juso_client import JusoClient
from app.domains.price.enums import HousingType
from app.domains.price.exceptions import AddressResolutionError
from app.domains.price.schemas import EnrichedPriceQuery
from app.domains.price.service import get_price
from app.models.enums import PropertyTypeEnum, RiskLevelEnum
from app.models.nest import Nest

logger = logging.getLogger("checklist.can_service")

# ────────────────────────────────────────────────────────────────
# 위험 등급 임계값
# ────────────────────────────────────────────────────────────────

RISK_THRESHOLD_SAFE = 0.7  # 70% 이하 → SAFE
RISK_THRESHOLD_CAUTION = 0.8  # 80% 이하 → CAUTION
RISK_THRESHOLD_DANGER = 0.9  # 90% 이하 → DANGER
# 90% 초과 → CRITICAL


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
# 위험 등급 판정
# ────────────────────────────────────────────────────────────────


def _calculate_risk_level(risk_ratio: float) -> RiskLevelEnum:
    """risk_ratio를 기반으로 위험 등급을 판정한다."""
    if risk_ratio <= RISK_THRESHOLD_SAFE:
        return RiskLevelEnum.SAFE
    if risk_ratio <= RISK_THRESHOLD_CAUTION:
        return RiskLevelEnum.CAUTION
    if risk_ratio <= RISK_THRESHOLD_DANGER:
        return RiskLevelEnum.DANGER
    return RiskLevelEnum.CRITICAL


def _generate_risk_description(
    risk_level: RiskLevelEnum,
    risk_ratio: float,
    deposit: int,
    estimated_price: int,
    senior_claim_amount: int,
) -> str:
    """위험 등급에 따른 설명 문구를 생성한다."""
    ratio_percent = risk_ratio * 100
    deposit_ratio = (deposit / estimated_price) * 100 if estimated_price > 0 else 0

    level_desc = {
        RiskLevelEnum.SAFE: "안전",
        RiskLevelEnum.CAUTION: "주의",
        RiskLevelEnum.DANGER: "위험",
        RiskLevelEnum.CRITICAL: "심각",
    }

    desc = level_desc.get(risk_level, "알수없음")

    if senior_claim_amount > 0:
        return (
            f"선순위채권({_format_krw(senior_claim_amount)}) + 보증금({_format_krw(deposit)})이 "
            f"시세({_format_krw(estimated_price)})의 {ratio_percent:.1f}%로 [{desc}] 수준입니다."
        )
    else:
        return (
            f"보증금({_format_krw(deposit)})이 시세({_format_krw(estimated_price)})의 "
            f"{deposit_ratio:.1f}%로 [{desc}] 수준입니다."
        )


def _calculate_thresholds(
    estimated_price: int,
    deposit: int,
) -> RiskThresholdData:
    """선순위채권 미입력 시 역산 임계값을 계산한다.

    각 등급의 최대 허용 선순위채권액:
        선순위채권 = 시세 × 임계비율 - 보증금
    """
    safe_max = int(estimated_price * RISK_THRESHOLD_SAFE - deposit)
    caution_max = int(estimated_price * RISK_THRESHOLD_CAUTION - deposit)
    danger_max = int(estimated_price * RISK_THRESHOLD_DANGER - deposit)

    # 음수면 0으로 처리
    safe_max = max(0, safe_max)
    caution_max = max(0, caution_max)
    danger_max = max(0, danger_max)

    if safe_max > 0:
        message = f"선순위채권이 {_format_krw(safe_max)} 이하면 안전, {_format_krw(caution_max)} 초과 시 위험합니다."
    else:
        message = (
            "보증금만으로도 시세의 70%를 초과합니다. 선순위채권이 있으면 위험합니다."
        )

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
        PriceNotFoundException,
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

    # 같은 둥지 30분 쿨다운 (Redis) — SET NX EX로 원자적 처리 (TOCTOU 방지)
    cooldown_key = f"risk:cooldown:nest:{nest_id}"
    is_new = await redis.set(cooldown_key, 1, nx=True, ex=1800)
    if not is_new:
        raise RiskCooldownException()

    # 유저당 1시간 10회 rate limit (Redis)
    rate_key = f"risk:rate:user:{user_id}"
    current = await redis.get(rate_key)
    if current is not None and int(current) >= 10:
        raise RiskUserRateLimitException()

    count = await redis.incr(rate_key)
    if count == 1:
        await redis.expire(rate_key, 3600)

    # 2. 주택 유형 확인
    property_type = nest.property_type.code
    housing_type = _property_to_housing(property_type)
    is_dagagu = _is_dagagu(property_type)

    # 3. 전용면적 확인 (다가구/단독 제외)
    exclusive_area = nest.exclusive_area
    if exclusive_area is None and property_type not in (
        PropertyTypeEnum.DAGAGU,
        PropertyTypeEnum.DETACHED,
    ):
        raise MissingExclusiveAreaException(nest_id)

    # 다가구/단독은 전용면적 0으로 처리 (시세 조회 시 다른 기준 사용)
    if exclusive_area is None:
        exclusive_area = 0.0

    # 4. 시세 조회 - Juso API로 주소 정규화 (PNU/법정동코드 등 채우기)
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

    # 5. 위험도 계산
    deposit = nest.deposit
    senior = senior_claim_amount if senior_claim_amount is not None else 0

    # risk_ratio = (선순위채권 + 보증금) / 시세
    risk_ratio = (senior + deposit) / estimated_price if estimated_price > 0 else 1.0

    # gap_ratio = (시세 - 보증금) / 시세 × 100
    gap_ratio = (
        ((estimated_price - deposit) / estimated_price * 100)
        if estimated_price > 0
        else 0.0
    )

    # 6. 위험 등급 판정
    risk_level = _calculate_risk_level(risk_ratio)
    risk_description = _generate_risk_description(
        risk_level, risk_ratio, deposit, estimated_price, senior
    )

    # 7. 선순위채권 미입력 시 역산 (다가구만)
    threshold = None
    if is_dagagu and senior_claim_amount is None:
        threshold = _calculate_thresholds(estimated_price, deposit)

    # 8. 결과 생성
    inputs = RiskInputsData(
        deposit=deposit,
        exclusive_area=exclusive_area if exclusive_area > 0 else None,
        estimated_price=estimated_price,
        price_source=price_source,
        price_rank=price_rank,
        senior_claim_amount=senior_claim_amount,
    )

    logger.info(
        "[CAN] 위험도 분석 완료: nest=%s, risk_ratio=%.2f, level=%s",
        nest_id,
        risk_ratio,
        risk_level.value,
    )

    return RiskAnalysisData(
        inputs=inputs,
        risk_ratio=round(risk_ratio, 4),
        gap_ratio=round(gap_ratio, 2),
        risk_level=risk_level,
        risk_description=risk_description,
        insurance_eligible=None,  # 보증보험은 별도 기능
        insurance_ineligible_reasons=None,
        threshold=threshold,
        formula="(선순위채권 + 보증금) / 시세",
    )
