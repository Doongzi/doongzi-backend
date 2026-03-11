import asyncio
from datetime import datetime

from sqlalchemy import select

from app.core.security import get_password_hash
from app.db.session import async_session_factory
from app.models.enums import PropertyTypeEnum, ProviderEnum
from app.models.nest import Nest, PropertyType
from app.models.user import User


async def main() -> None:
    suffix = datetime.now().strftime("%Y%m%d%H%M%S")
    email = f"dummy-nest-{suffix}@example.com"
    password = "Test1234!"
    nickname = f"dummy_nest_{suffix}"

    async with async_session_factory() as session:
        result = await session.execute(
            select(PropertyType).where(PropertyType.code == PropertyTypeEnum.APARTMENT)
        )
        property_type = result.scalar_one_or_none()

        if property_type is None:
            property_type = PropertyType(
                code=PropertyTypeEnum.APARTMENT,
                name="아파트",
            )
            session.add(property_type)
            await session.flush()

        user = User(
            email=email,
            password=get_password_hash(password),
            nickname=nickname,
            provider=ProviderEnum.LOCAL,
        )
        session.add(user)
        await session.flush()

        nest = Nest(
            user_id=user.id,
            type_id=property_type.id,
            address_road="서울특별시 강서구 등촌로13자길 33-9",
            address_detail="제2층 제203호",
            name=f"발급테스트둥지-{suffix}",
            deposit=10000000,
            rent=500000,
            memo="발급 통합 테스트용 더미 데이터",
        )
        session.add(nest)
        await session.commit()

        print("dummy user and nest created")
        print(f"user_email={email}")
        print(f"user_password={password}")
        print(f"user_id={user.id}")
        print(f"nest_id={nest.id}")
        print(f"address_road={nest.address_road}")
        print(f"address_detail={nest.address_detail}")


if __name__ == "__main__":
    asyncio.run(main())
