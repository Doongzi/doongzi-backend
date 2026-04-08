"""
등기부등본 LLM 분석 서비스를 직접 호출하는 테스트용 스크립트입니다.

사용법:
    docker compose ... exec app uv run python -m tests.scripts.test_llm_registry

fixtures/registry/ocr_text.json을 ocr_text로 주입한 File 레코드를 생성하고
analyze_registry_with_llm()을 직접 호출하여 결과를 출력합니다.
"""

import asyncio
import json
from pathlib import Path

from sqlalchemy import select

from app.core.security import get_password_hash
from app.db.session import async_session_factory
from app.domains.checklist.services.llm_service import analyze_registry_with_llm
from app.models.analysis import File
from app.models.enums import (
    ContractTypeEnum,
    DocumentTypeEnum,
    PropertyTypeEnum,
    ProviderEnum,
)
from app.models.nest import Nest, PropertyType
from app.models.user import User

FIXTURE_PATH = (
    Path(__file__).parent.parent / "clients" / "fixtures" / "registry" / "ocr_text.json"
)

SEED_EMAIL = "llm-test@example.com"
SEED_PASSWORD = "Test1234!"
SEED_NICKNAME = "LLM테스트유저"
SEED_NEST_NAME = "LLM테스트둥지"
SEED_NEST_ADDRESS = "서울특별시 중구 난계로17길 16"


async def main() -> None:
    ocr_text = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    async with async_session_factory() as session:
        # 1. PropertyType 확인
        pt_result = await session.execute(
            select(PropertyType).where(PropertyType.code == PropertyTypeEnum.APARTMENT)
        )
        property_type = pt_result.scalar_one_or_none()
        if property_type is None:
            property_type = PropertyType(
                code=PropertyTypeEnum.APARTMENT,
                name=PropertyTypeEnum.APARTMENT.name_ko,
            )
            session.add(property_type)
            await session.flush()

        # 2. 유저 생성 (없으면)
        user_result = await session.execute(
            select(User).where(User.email == SEED_EMAIL)
        )
        user = user_result.scalar_one_or_none()
        if user is None:
            user = User(
                email=SEED_EMAIL,
                password=get_password_hash(SEED_PASSWORD),
                nickname=SEED_NICKNAME,
                provider=ProviderEnum.LOCAL,
            )
            session.add(user)
            await session.flush()
            print(f"유저 생성: {SEED_EMAIL}")
        else:
            print(f"유저 재사용: {SEED_EMAIL}")

        # 3. 둥지 생성 (없으면)
        nest_result = await session.execute(
            select(Nest).where(
                Nest.user_id == user.id,
                Nest.name == SEED_NEST_NAME,
            )
        )
        nest = nest_result.scalar_one_or_none()
        if nest is None:
            nest = Nest(
                user_id=user.id,
                type_id=property_type.id,
                address_road=SEED_NEST_ADDRESS,
                contract_type=ContractTypeEnum.WOLSE,
                deposit=50000000,
                rent=500000,
                name=SEED_NEST_NAME,
            )
            session.add(nest)
            await session.flush()
            print(f"둥지 생성: {SEED_NEST_NAME}")
        else:
            print(f"둥지 재사용: {SEED_NEST_NAME}")

        # 4. File 레코드 생성 (ocr_text 주입)
        file_record = File(
            nest_id=nest.id,
            document_type=DocumentTypeEnum.REGISTRY,
            ocr_text=ocr_text,
        )
        session.add(file_record)
        await session.flush()
        await session.commit()
        print(f"File 레코드 생성: file_id={file_record.id}")

        # 5. LLM 분석 호출
        print("\nLLM 분석 요청 중...")
        report = await analyze_registry_with_llm(
            db=session,
            nest_id=nest.id,
            user_id=user.id,
        )

    print("\n=== LLM 분석 결과 ===")
    print(f"report_id : {report.id}")
    print(f"ai_model  : {report.ai_model}")
    print(f"summary   : {report.summary}")
    print(
        f"output_report:\n{json.dumps(report.output_report, ensure_ascii=False, indent=2)}"
    )


if __name__ == "__main__":
    asyncio.run(main())
