from functools import lru_cache
from typing import Dict
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core import Settings, settings

# FastAPI 앱 인스턴스 생성
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="부동산 계약 체크리스트 및 권리분석 자동화 서비스 백엔드 API",
)

# CORS 미들웨어 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # TODO: 운영 환경에서는 실제 도메인으로 제한해야 함
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@lru_cache()
def get_settings() -> Settings:
    """
    애플리케이션 설정을 반환하는 함수입니다.

    Input:
        없음

    Output:
        Settings: 애플리케이션 설정 객체

    Exception:
        없음

    Description:
        - FastAPI의 Depends()를 통해 의존성 주입 시 사용하기 위한 설정 반환 함수입니다.
        - @lru_cache를 사용하여 매번 파일을 읽지 않고 메모리에 캐싱된 인스턴스를 반환하여 성능을 최적화합니다.
    """
    return Settings()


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
