import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.checklist.schemas import LLMReportData


async def analyze_registry_with_llm(
    db: AsyncSession,
    nest_id: uuid.UUID,
    user_id: uuid.UUID,
) -> LLMReportData:
    pass
