from typing import Dict
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# FastAPI 앱 인스턴스 생성
app = FastAPI(
    title="Doongzi Backend API",
    description="부동산 계약 체크리스트 및 권리분석 자동화 서비스 백엔드 API",
    version="1.0.0",
)

# CORS 미들웨어 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # TODO: 운영 환경에서는 실제 도메인으로 제한해야 함
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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
    return {"status": "ok", "message": "Doongzi API server is running smoothly."}


# Root API (접속 테스트용)
@app.get("/", tags=["System"])
async def root() -> Dict[str, str]:
    """
    루트 경로 접속 시 환영 메시지를 반환합니다.

    Input:
        없음

    Output:
        Dict[str, str]: 환영 메시지 및 Swagger UI 경로 안내

    Exception:
        없음

    Description:
        - 루트 주소(/)로 접속했을 때 서버가 켜져 있는지 직관적으로 확인하기 위한 기본 API입니다.
    """
    return {"message": "Welcome to Doongzi API! Go to /docs for Swagger UI."}
