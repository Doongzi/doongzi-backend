import asyncio

from sqlalchemy import select

from app.core.security import get_password_hash
from app.db.session import async_session_factory
from app.models.enums import PropertyTypeEnum, ProviderEnum
from app.models.nest import Nest, PropertyType
from app.models.user import User

SEED_USER_EMAIL = "seed-issuance@example.com"
SEED_USER_PASSWORD = "Test1234!"
SEED_USER_NICKNAME = "발급테스트둥지"
SEED_NEST_NAME = "발급테스트둥지"
SEED_NEST_ADDRESS_ROAD = "서울특별시 도봉구 마들로 696"
SEED_NEST_ADDRESS_DETAIL = "3층 303호"
SEED_NEST_MEMO = "발급 통합 테스트용 더미 데이터"


async def main() -> None:
    async with async_session_factory() as session:
        property_type_result = await session.execute(
            select(PropertyType).where(PropertyType.code == PropertyTypeEnum.APARTMENT)
        )
        property_type = property_type_result.scalar_one_or_none()

        if property_type is None:
            property_type = PropertyType(
                code=PropertyTypeEnum.APARTMENT,
                name="아파트",
            )
            session.add(property_type)
            await session.flush()
            property_type_action = "생성"
        else:
            property_type.name = "아파트"
            property_type_action = "갱신"

        user_result = await session.execute(
            select(User).where(User.email == SEED_USER_EMAIL)
        )
        user = user_result.scalar_one_or_none()

        if user is None:
            user = User(
                email=SEED_USER_EMAIL,
                password=get_password_hash(SEED_USER_PASSWORD),
                nickname=SEED_USER_NICKNAME,
                provider=ProviderEnum.LOCAL,
            )
            session.add(user)
            await session.flush()
            user_action = "생성"
        else:
            user.password = get_password_hash(SEED_USER_PASSWORD)
            user.nickname = SEED_USER_NICKNAME
            user.provider = ProviderEnum.LOCAL
            user_action = "갱신"

        nest_result = await session.execute(
            select(Nest)
            .where(
                Nest.user_id == user.id,
                Nest.name == SEED_NEST_NAME,
            )
            .order_by(Nest.created_at.asc())
        )
        nest = nest_result.scalars().first()

        if nest is None:
            nest = Nest(
                user_id=user.id,
                type_id=property_type.id,
                address_road=SEED_NEST_ADDRESS_ROAD,
                address_detail=SEED_NEST_ADDRESS_DETAIL,
                name=SEED_NEST_NAME,
                deposit=10000000,
                rent=500000,
                memo=SEED_NEST_MEMO,
            )
            session.add(nest)
            await session.flush()
            nest_action = "생성"
        else:
            nest.type_id = property_type.id
            nest.address_road = SEED_NEST_ADDRESS_ROAD
            nest.address_detail = SEED_NEST_ADDRESS_DETAIL
            nest.name = SEED_NEST_NAME
            nest.deposit = 10000000
            nest.rent = 500000
            nest.memo = SEED_NEST_MEMO
            nest_action = "갱신"

        await session.commit()

        print("발급 테스트용 더미 사용자와 둥지를 준비했습니다")
        print(f"주택유형={property_type_action}")
        print(f"사용자={user_action}")
        print(f"둥지={nest_action}")
        print(f"사용자_이메일={SEED_USER_EMAIL}")
        print(f"사용자_비밀번호={SEED_USER_PASSWORD}")
        print(f"사용자_ID={user.id}")
        print(f"둥지_ID={nest.id}")
        print(f"도로명주소={nest.address_road}")
        print(f"상세주소={nest.address_detail}")


if __name__ == "__main__":
    asyncio.run(main())
