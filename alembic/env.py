import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

from app.core.config import get_settings
from app.models.base import Base
import app.models

# Alembic 환경 설정
config = context.config

# 로깅 설정
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# 모델의 메타데이터를 Alembic이 인식할 수 있도록 설정
target_metadata = Base.metadata

# 환경변수에서 데이터베이스 URL을 가져와 Alembic 설정에 동적으로 적용
settings = get_settings()
config.set_main_option("sqlalchemy.url", str(settings.database_url))


def run_migrations_offline() -> None:
    """
    오프라인 모드로 데이터베이스 마이그레이션을 실행합니다.

    Input:
        없음

    Output:
        None

    Exception:
        없음

    Description:
        - 실제 데이터베이스에 연결하지 않고 SQL 스크립트(DDL) 파일만 생성할 때 사용합니다.
        - 파이썬 모델(Base.metadata)과 현재 설정을 바탕으로 변경 지시서를 만듭니다.
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """
    동기식 컨텍스트 내에서 실제 마이그레이션 작업을 수행합니다.

    Input:
        connection (Connection): SQLAlchemy 데이터베이스 커넥션 객체

    Output:
        None

    Exception:
        SQLAlchemyError: 마이그레이션 쿼리 실행 중 데이터베이스 에러 발생 시

    Description:
        - 비동기 연결(async connection) 위에서 동기적으로 마이그레이션을 실행하기 위한 헬퍼 함수입니다.
        - Alembic의 핵심 실행 함수인 context.run_migrations()를 호출합니다.
    """
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """
    비동기 데이터베이스 엔진을 생성하고 마이그레이션을 위임합니다.

    Input:
        없음

    Output:
        None

    Exception:
        SQLAlchemyError: 데이터베이스 연결 실패 시

    Description:
        - 환경 설정 객체에서 데이터베이스 URL을 명시적으로 가져와 비동기 엔진을 생성합니다.
        - 생성된 비동기 커넥션을 활용하여 do_run_migrations 함수를 동기적으로 실행(run_sync)합니다.
    """
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = str(settings.database_url)
    
    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """
    온라인 모드로 데이터베이스 마이그레이션을 실행합니다.

    Input:
        없음

    Output:
        None

    Exception:
        없음

    Description:
        - 실제 데이터베이스 서버에 연결하여 테이블 생성 및 스키마 변경 사항을 직접 반영합니다.
        - 내부적으로 비동기 함수인 run_async_migrations를 이벤트 루프(asyncio.run)에서 실행합니다.
    """
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()