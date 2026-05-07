"""보증보험 가입 가능 여부 판정 라우터.

POST /api/v1/nests/{nestId}/analysis/insurance: 새 판정을 트리거한다.
GET  /api/v1/nests/{nestId}/analysis/insurance: 저장된 최신 판정 결과를 조회한다.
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
    InsuranceAnalysisData,
    InsuranceAnalysisRequest,
    InsuranceReportData,
)
from app.domains.checklist.services.insurance_service import (
    analyze_insurance_eligibility,
    get_latest_insurance_analysis,
)

router = APIRouter()


@router.post(
    "/insurance",
    response_model=BaseResponse[InsuranceAnalysisData],
    status_code=status.HTTP_200_OK,
)
async def analyze_insurance(
    nestId: uuid.UUID,
    request: InsuranceAnalysisRequest,
    db: AsyncSession = Depends(get_db),
    http_client: httpx.AsyncClient = Depends(get_http_client),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
    redis: Redis = Depends(get_cache_redis),
) -> BaseResponse[InsuranceAnalysisData]:
    """
    Input:
        nestId (uuid.UUID): 보증보험 가입 가능 여부 판정 대상 둥지 ID
        request (InsuranceAnalysisRequest): 선순위 임차인 보증금 (다가구용, 선택적)
        db (AsyncSession): 비동기 데이터베이스 세션
        http_client (httpx.AsyncClient): 외부 API 호출용 HTTP 클라이언트
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[InsuranceAnalysisData]: 보증보험 가입 가능 여부 및 미충족 사유

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        InsuranceCooldownException(429): 같은 둥지에 30분 내 재요청한 경우
        InsuranceUserRateLimitException(429): 유저의 시간당 요청 횟수 초과 (10회)

    Description:
        - HUG 전세보증금반환보증 가입 요건을 기반으로 가입 가능 여부를 판정합니다.
        - 체크 항목: 보증금 한도, 담보인정비율, 선순위채권비율, 위반건축물, 권리침해
        - 시세를 자동 조회하여 담보인정비율 및 선순위채권비율을 검증합니다.
    """
    result = await analyze_insurance_eligibility(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        redis=redis,
        http_client=http_client,
        senior_claim_amount=request.senior_claim_amount,
    )

    return BaseResponse(data=result)


@router.get(
    "/insurance",
    response_model=BaseResponse[InsuranceReportData | None],
    status_code=status.HTTP_200_OK,
)
async def get_insurance_report(
    nestId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[InsuranceReportData | None]:
    """저장된 보증보험 판정 결과(최신 1건)를 조회한다.

    Output:
        BaseResponse[InsuranceReportData | None]: 저장된 결과. 판정 이력이 없거나
        깡통 분석만 수행한 경우 data=null.

    Exception:
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우

    Description:
        - 새 판정을 수행하지 않으며, 외부 API/DB 쓰기/쿨다운에 영향을 주지 않는다.
        - 결과가 없으면 data=null. FE는 이 경우 POST를 호출해 새 판정을 트리거한다.
    """
    result = await get_latest_insurance_analysis(
        db=db,
        nest_id=nestId,
        user_id=user_id,
    )
    return BaseResponse(data=result)
