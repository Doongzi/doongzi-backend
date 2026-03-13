"""Price 모듈 패키지 초기화.

외부(Service 레이어 등)에서 price 모듈의 주요 타입을 단일 경로로 import할 수 있도록 re-export한다.

사용 예시:
    from app.domains.checklist.utils.price import (
        HousingType,
        PriceSource,
        ResolvedAddress,
        EnrichedPriceQuery,
        PriceResult,
        PriceClientError,
        AddressResolutionError,
    )
"""

from __future__ import annotations

from app.domains.checklist.utils.price.address import ResolvedAddress
from app.domains.checklist.utils.price.enums import HousingType, PriceSource
from app.domains.checklist.utils.price.exceptions import (
    AddressResolutionError,
    DataParsingError,
    PriceClientError,
    SourceUnavailableError,
)
from app.domains.checklist.utils.price.schemas import EnrichedPriceQuery, PriceResult

__all__ = [
    # enums
    "HousingType",
    "PriceSource",
    # address
    "ResolvedAddress",
    # schemas
    "EnrichedPriceQuery",
    "PriceResult",
    # exceptions
    "PriceClientError",
    "AddressResolutionError",
    "DataParsingError",
    "SourceUnavailableError",
]
