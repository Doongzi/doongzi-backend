"""체크리스트 팩토리 파이프라인에 전달되는 둥지 컨텍스트 모델."""

from pydantic import BaseModel, Field

from app.models.enums import ContractTypeEnum, PropertyTypeEnum


class NestContext(BaseModel):
    """체크리스트 항목 목록 결정에 필요한 둥지 정보."""

    property_type: PropertyTypeEnum
    contract_type: ContractTypeEnum
    deposit: int = Field(..., ge=0, description="보증금 (만원 단위)")
    rent: int = Field(..., ge=0, description="월세 (만원 단위)")
    address_road: str = Field(..., description="도로명 주소 (임대차신고제 지역 판별용)")
