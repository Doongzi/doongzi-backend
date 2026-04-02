"""
OCR 작업을 Redis 큐에 직접 발행하는 테스트용 스크립트입니다.

사용법:
    make dispatch-ocr-task

S3_KEY만 실제 S3에 올려둔 테스트 PDF 경로로 변경 후 실행하세요.
나머지(유저, 둥지, File 레코드, OcrTask)는 자동으로 생성됩니다.
발행 후 SUCCESS/FAILED가 될 때까지 자동으로 폴링합니다.
"""

import asyncio

from sqlalchemy import select

from app.core.celery_app import celery_app
from app.core.security import get_password_hash
from app.db.session import async_session_factory
from app.models.analysis import File
from app.models.enums import (
    ContractTypeEnum,
    DocumentTypeEnum,
    PropertyTypeEnum,
    ProviderEnum,
    TaskStatusEnum,
)
from app.models.nest import Nest, PropertyType
from app.models.ocr import OcrTask
from app.models.user import User

# -----------------------------------------------
# S3에 올려둔 테스트 PDF 경로로 변경하세요
S3_KEY = "issuance/registry/6859d2ae-3b04-4282-878b-dd41d8ca19e8/test_registry.pdf"
# -----------------------------------------------

SEED_EMAIL = "ocr-test@example.com"
SEED_PASSWORD = "Test1234!"
SEED_NICKNAME = "OCR테스트유저"
SEED_NEST_NAME = "OCR테스트둥지"
SEED_NEST_ADDRESS = "서울특별시 강남구 테헤란로 123"

POLL_INTERVAL_SEC = 3
POLL_TIMEOUT_SEC = 300


async def main() -> None:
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

        # 4. File 레코드 생성
        file_record = File(
            nest_id=nest.id,
            document_type=DocumentTypeEnum.REGISTRY,
            s3_url=S3_KEY,
        )
        session.add(file_record)
        await session.flush()
        print(f"File 레코드 생성: file_id={file_record.id}")

        # 5. OcrTask(PENDING) 먼저 생성
        ocr_task = OcrTask(
            nest_id=nest.id,
            file_id=file_record.id,
            status=TaskStatusEnum.PENDING,
        )
        session.add(ocr_task)
        await session.flush()
        ocr_task_id = ocr_task.id
        file_id = file_record.id
        await session.commit()
        print(f"OcrTask 생성: ocr_task_id={ocr_task_id}")

        # 6. Redis 큐 발행
        try:
            result = celery_app.send_task(
                "ocr.process_registry_document",
                kwargs={
                    "file_id": str(file_id),
                    "s3_key": S3_KEY,
                    "ocr_task_id": str(ocr_task_id),
                },
                queue="ocr",
            )
            print(f"Redis 큐 발행 완료: celery_task_id={result.id}")
        except Exception as e:
            print(f"Redis 큐 발행 실패: {e}")
            return

        print()
        print("=== OCR 작업 발행 완료 ===")
        print(f"ocr_task_id : {ocr_task_id}")
        print("status      : PENDING")
        print()

        # 7. 폴링
        elapsed = 0
        print(
            f"워커 처리 대기 중... (최대 {POLL_TIMEOUT_SEC}초, {POLL_INTERVAL_SEC}초 간격)"
        )
        while elapsed < POLL_TIMEOUT_SEC:
            await asyncio.sleep(POLL_INTERVAL_SEC)
            elapsed += POLL_INTERVAL_SEC

            session.expire_all()
            poll_result = await session.execute(
                select(OcrTask).where(OcrTask.id == ocr_task_id)
            )
            ocr_task = poll_result.scalar_one()

            print(f"  [{elapsed:>3}s] status={ocr_task.status}")

            if ocr_task.status in (TaskStatusEnum.SUCCESS, TaskStatusEnum.FAILED):
                break

        print()
        if ocr_task.status == TaskStatusEnum.SUCCESS:
            print("=== 결과: SUCCESS ===")
            file_result = await session.get(File, file_id)
            print(
                f"ocr_text 저장 여부: {'있음' if file_result and file_result.ocr_text else '없음'}"
            )
        elif ocr_task.status == TaskStatusEnum.FAILED:
            print("=== 결과: FAILED ===")
            print(f"error_code: {ocr_task.error_code}")
        else:
            print(f"=== 타임아웃 ({POLL_TIMEOUT_SEC}초 초과) ===")
            print(f"최종 status: {ocr_task.status}")


if __name__ == "__main__":
    asyncio.run(main())
