from typing import Dict

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.api.v1.api_router import api_router
from app.core.exceptions import AppBaseException

# 서버 실행 시 환경 설정을 로드하여 전역 변수로 보관
settings = get_settings()

# FastAPI 앱 인스턴스 생성
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="부동산 계약 체크리스트 및 권리분석 자동화 서비스 백엔드 API",
)

# CORS 미들웨어 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALL_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# v1 API 라우터 등록
app.include_router(api_router, prefix="/api/v1")


# Health Check API (서버 및 로드밸런서 상태 확인용)
@app.get("/health", tags=["System"])
async def health_check() -> Dict[str, str]:
    """
    서버 및 로드밸런서 상태를 확인합니다.

    Input:
        없음

    Output:
        Dict[str, str]: 상태(status)와 확인 메시지(message)

    Exception:
        없음

    Description:
        - 도커 컨테이너, AWS 로드밸런서 등에서 서버가 정상적으로 응답하는지 주기적으로 찔러보는 용도의 엔드포인트입니다.
    """
    return {
        "status": "ok",
        "message": f"{settings.APP_NAME} server is running smoothly.",
    }


def setup_exception_handler(app_instance: FastAPI) -> None:
    """
    애플리케이션의 전역 예외 핸들러를 설정합니다.

    Input:
        app_instance (FastAPI): 핸들러를 등록할 FastAPI 객체

    Output:
        None: 결과값 없음

    Exception:
        None: 발생 가능한 예외 상황 없음

    Description:
        - AppBaseException을 상속받은 모든 예외를 잡아 공통 JSON 포맷으로 반환합니다.
    """

    @app_instance.exception_handler(AppBaseException)
    async def app_base_exception_handler(request: Request, exc: AppBaseException):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "status": exc.status_code,
                "message": exc.detail,
            },
        )


# 핸들러 실행
setup_exception_handler(app)
