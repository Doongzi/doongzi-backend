from sqlalchemy import Column, String, Text, ForeignKey, Integer, Enum
from sqlalchemy.dialects.postgresql import UUID
import uuid
from .enums import PropertyTypeEnum
from .base import TimestampMixin, Base


class PropertyType(Base):
    __tablename__ = "property_type"
    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(Enum(PropertyTypeEnum, native_enum=False), nullable=False)
    name = Column(String(20), nullable=False)

    @classmethod
    def seed(cls, session):
        """초기 데이터를 DB에 밀어넣을 때 사용하는 헬퍼 메서드"""
        for e in PropertyTypeEnum:
            exists = session.query(cls).filter_by(code=e).first()
            if not exists:
                session.add(cls(code=e, name=e.name_ko))
        session.commit()


class Nest(Base, TimestampMixin):
    __tablename__ = "nest"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # 회원 탈퇴 시 매물도 영구 삭제하도록 CASCADE로 설정
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("user.id", on_delete="CASCADE"), nullable=False
    )
    # 주택 유형이 사용 중이면 삭제를 막도록 RESTRICT로 설정
    type_id = Column(
        Integer, ForeignKey("property_type.id", on_delete="RESTRICT"), nullable=False
    )

    address_road = Column(String(255), nullable=False)
    address_detail = Column(String(255), nullable=True)
    name = Column(String(100), nullable=False)
    deposit = Column(Integer, nullable=True)
    rent = Column(Integer, nullable=True)
    memo = Column(Text, nullable=True)
    image_url = Column(String(100), nullable=True)


class TypeItemMapping(Base):
    __tablename__ = "type_item_mapping"
    id = Column(Integer, primary_key=True, autoincrement=True)
    # 주택 유형이 삭제되면 매핑 정보도 삭제하도록 CASCADE로 설정
    type_id = Column(
        Integer, ForeignKey("property_type.id", on_delete="CASCADE"), nullable=False
    )
    # 체크리스트 항목이 삭제되면 매핑 정보도 삭제하도록 CASCADE로 설정
    item_id = Column(
        Integer, ForeignKey("checklist_item.id", on_delete="CASCADE"), nullable=False
    )
