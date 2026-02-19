from sqlalchemy import Column, String, Text, ForeignKey, Enum, DateTime
from sqlalchemy.dialects.postgresql import UUID
from datetime import datetime
import uuid
from .enums import ProviderEnum, IssueTypeEnum
from .base import TimestampMixin, Base


class User(Base, TimestampMixin):
    __tablename__ = "user"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(100), unique=True, nullable=True)
    password = Column(String(255), nullable=True)
    nickname = Column(String(30), unique=True, nullable=False)
    provider = Column(Enum(ProviderEnum, native_enum=False), nullable=False)
    social_id = Column(String(255), nullable=True)
    profile_url = Column(String(255), nullable=True)


class Issue(Base):
    __tablename__ = "issue"
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # 회원 탈퇴 시 이슈는 삭제하지 않고 user_id만 NULL로 변경하도록 SET NULL로 설정
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("user.id", on_delete="SET NULL"), nullable=True
    )

    type = Column(Enum(IssueTypeEnum, native_enum=False), nullable=False)
    title = Column(String(255), nullable=False)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
