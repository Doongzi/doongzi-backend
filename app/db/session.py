from collections.abc import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from app.core.config import get_settings

# 서버 기동 시점에 설정 객체를 캐싱
settings = get_settings()

# 비동기 데이터베이스 엔진 생성
engine = create_async_engine(
    str(settings.database_url),
    echo=False,           # SQL 쿼리 로그 출력 여부 (개발 시 True로 변경 가능)
    pool_size=10,         # 유지할 기본 커넥션 수
    max_overflow=20,      # 트래픽 폭주 시 추가로 생성할 커넥션 최대치
    pool_recycle=3600,    # 1시간마다 커넥션을 갱신하여 DB 연결 끊김 방지
    pool_pre_ping=True,   # 쿼리 실행 전 커넥션 유효성 사전 검사 (안정성 확보)
)

# 비동기 세션 팩토리 생성
async_session_factory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    데이터베이스 비동기 세션을 생성하고 반환합니다.

    Input:
        없음

    Output:
        AsyncGenerator[AsyncSession, None]: 비동기 데이터베이스 세션 제너레이터

    Exception:
        SQLAlchemyError: 데이터베이스 연결 또는 세션 생성 실패 시 발생할 수 있음

    Description:
        - FastAPI 라우터나 서비스 로직에서 Depends(get_db) 형태로 주입받아 사용합니다.
        - 요청 단위로 새로운 세션을 열고, 처리가 완료되면(finally) 안전하게 세션을 닫아 커넥션 풀로 반환합니다.
    """
    async with async_session_factory() as session:
        try:
            yield session
        finally:
            await session.close()