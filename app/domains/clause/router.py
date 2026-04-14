import uuid

from fastapi import APIRouter, Depends, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import get_current_user_uuid
from app.core.redis import get_cache_redis
from app.core.schemas import BaseResponse
from app.db.session import get_db
from app.domains.clause.schemas import (
    ClauseAnalyzeRequest,
    ClauseTaskData,
    ClauseTaskStatusData,
    ClauseAnalysisData,
)
from app.domains.clause.service import (
    analyze_clauses,
    get_clause_task,
    poll_and_process,
)

router = APIRouter()


@router.post(
    "/analyze",
    response_model=BaseResponse[list[ClauseTaskData]],
    status_code=status.HTTP_202_ACCEPTED,
)
async def analyze_clauses_endpoint(
    nestId: uuid.UUID,
    payload: ClauseAnalyzeRequest,
    db: AsyncSession = Depends(get_db),
    redis: Redis = Depends(get_cache_redis),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[list[ClauseTaskData]]:
    """
    Input:
        nestId (uuid.UUID): 분석 대상 둥지 ID
        payload.clauses (list[str]): 분석할 특약 문장 목록
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[list[ClauseTaskData]]: 생성된 task_id 목록 (PENDING 상태)

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        ClauseUserRateLimitException(429): 유저의 1시간 요청 횟수(10회) 초과
    Description:
        - 특약 문장 1개당 ClauseTask(PENDING) 1개 생성 후 clause-worker에 발행합니다.
        - 유저당 1시간 10회 rate limit을 적용합니다. (Redis)
        - 클라이언트는 반환된 task_id로 상태를 폴링합니다.
    """
    tasks = await analyze_clauses(
        db=db,
        redis=redis,
        nest_id=nestId,
        user_id=user_id,
        clauses=payload.clauses,
    )

    return BaseResponse(
        status=status.HTTP_202_ACCEPTED,
        message="Accepted",
        data=[ClauseTaskData(task_id=t.id, status=t.status) for t in tasks],
    )


@router.get(
    "/{taskId}",
    response_model=BaseResponse[ClauseTaskStatusData],
    status_code=status.HTTP_200_OK,
)
async def get_clause_task_endpoint(
    nestId: uuid.UUID,
    taskId: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user_id: uuid.UUID = Depends(get_current_user_uuid),
) -> BaseResponse[ClauseTaskStatusData]:
    """
    Input:
        nestId (uuid.UUID): 둥지 ID
        taskId (uuid.UUID): 조회할 ClauseTask ID
        user_id (uuid.UUID): JWT access token에서 추출한 현재 사용자 ID

    Output:
        BaseResponse[ClauseTaskStatusData]: task 상태 + 완료 시 분석 결과

    Exception:
        MissingTokenException(401): Authorization 헤더가 없는 경우
        WrongTokenTypeException(401): refresh token을 전달한 경우
        InvalidTokenException(401): 토큰이 유효하지 않거나 UUID 형식이 아닌 경우
        NestNotFoundException(404): 대상 둥지를 찾을 수 없는 경우
        NestPermissionException(403): 요청 사용자가 둥지 소유자가 아닌 경우
        ClauseTaskNotFoundException(404): 해당 task를 찾을 수 없는 경우

    Description:
        - worker 완료 여부를 확인하고 완료됐으면 LLM 호출 후 결과를 저장합니다.
        - PENDING/PROCESSING이면 status만 반환, SUCCESS이면 analysis 결과도 함께 반환합니다.
        - 프론트는 SUCCESS 또는 FAILED가 될 때까지 폴링합니다.
    """
    # 권한 검증 먼저 (LLM 호출 전 403 차단)
    await get_clause_task(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        clause_task_id=taskId,
    )

    # worker 완료 체크 + LLM 처리
    await poll_and_process(db=db, clause_task_id=taskId)

    # 최신 상태 재조회 (analysis 포함)
    task = await get_clause_task(
        db=db,
        nest_id=nestId,
        user_id=user_id,
        clause_task_id=taskId,
    )

    analysis_data = None
    if task.analysis:
        analysis_data = ClauseAnalysisData.model_validate(task.analysis)

    return BaseResponse(
        status=status.HTTP_200_OK,
        message="OK",
        data=ClauseTaskStatusData(
            task_id=task.id,
            input_clause=task.input_clause,
            status=task.status,
            error_code=task.error_code,
            analysis=analysis_data,
        ),
    )
