"""깡통전세 위험도 분석 라우터.

POST /api/v1/nests/{nestId}/analysis/risk: 새 분석을 트리거한다.
GET  /api/v1/nests/{nestId}/analysis/risk: 저장된 최신 분석 결과를 조회한다.
"""

import uuid

import httpx
from fastapi import APIRouter, Depends, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user_uuid, get_http_client
from app.core.redis import get_cache_redis
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.checklist.schemas import (
    RiskAnalysisData,
    RiskAnalysisRequest,
    RiskReportData,
)
from app.domains.checklist.services.can_service import (
    analyze_underwater_risk,
    get_latest_risk_analysis,
)

router = APIRouter()


@router.post(
    "/risk",
    response_model=BaseResponse[RiskAnalysisData],
    status_code=status.HTTP_200_OK,
)
async def analyze_risk(
    nestId: uuid.UUID,
    request: RiskAnalysisRequest,
    db: AsyncSession = Depends(get_db),
    http_client: httpx.AsyncClient = Depends(get_http_client),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    redis: Redis = Depends(get_cache_redis),
) -> BaseResponse[RiskAnalysisData]:
    """
    Input:
        nestId (uuid.UUID): 깡통전세 위험도 분석 대상 둥지 ID
        request (RiskAnalysisRequest): 선순위채권 금액 (다가구만, 선택적)
        db (AsyncSession): 비동기 데이터베이스 세션
        http_client (httpx.AsyncClient): 외부 API 호출용 HTTP 클라이언트
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[RiskAnalysisData]: 깡통전세 위험도 분석 결과

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        PriceNotFoundException(404): 시세를 조회할 수 없는 경우
        MissingExclusiveAreaException(400): 전용면적 정보가 없는 경우 (집합건물)
        RiskCooldownException(429): 같은 둥지에 30분 내 재요청한 경우
        RiskUserRateLimitException(429): 유저의 시간당 요청 횟수 초과 (10회)

    Description:
        - 둥지의 시세를 조회하여 깡통전세 위험도를 분석합니다.
        - 위험도 공식: risk_ratio = (선순위채권 + 보증금) / 시세
        - 위험 등급: SAFE(<=70%), CAUTION(70-80%), DANGER(80-90%), CRITICAL(>90%)
        - 다가구 주택의 경우 선순위채권을 입력받아 정확한 위험도를 계산합니다.
        - 선순위채권 미입력 시 역산하여 안전/위험 기준 금액을 안내합니다.
    """
    result = await analyze_underwater_risk(
        db=db,
        http_client=http_client,
        nest_id=nestId,
        user_id=user_id,
        redis=redis,
        senior_claim_amount=request.senior_claim_amount,
    )

    return BaseResponse(data=result)


@router.get(
    "/risk",
    response_model=BaseResponse[RiskReportData | None],
    status_code=status.HTTP_200_OK,
)
async def get_risk_report(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[RiskReportData | None]:
    """저장된 깡통전세 분석 결과(최신 1건)를 조회한다.

    Output:
        BaseResponse[RiskReportData | None]: 저장된 결과. 분석 이력이 없으면 data=null.

    Exception:
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 새 분석을 수행하지 않으며, 외부 API/DB 쓰기/쿨다운에 영향을 주지 않는다.
        - 결과가 없으면 data=null. FE는 이 경우 POST를 호출해 새 분석을 트리거한다.
    """
    result = await get_latest_risk_analysis(
        db=db,
        nest_id=nestId,
        user_id=user_id,
    )
    return BaseResponse(data=result)
