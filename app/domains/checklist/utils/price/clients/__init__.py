"""Client Factory 및 레지스트리.

Strategy + Factory 패턴: PriceSource별 client 클래스를 등록하고 인스턴스를 생성한다.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.domains.checklist.utils.price.clients.base_client import BaseClient
from app.domains.checklist.utils.price.enums import PriceSource

if TYPE_CHECKING:
    import httpx


class ClientFactory:
    """PriceSource별로 등록된 client 클래스를 관리하고 인스턴스를 생성한다.

    사용법:
        @ClientFactory.register(PriceSource.RTECH)
        class RtechClient(BaseClient):
            ...

        clients = ClientFactory.create_clients(
            sources=[PriceSource.RTECH, PriceSource.SAFE_JEONSE],
            http_client=http_client,
        )
    """

    _registry: dict[PriceSource, type[BaseClient]] = {}

    @classmethod
    def register(cls, source: PriceSource):
        """데코레이터: client 클래스를 소스별로 등록한다."""

        def decorator(client_cls: type[BaseClient]) -> type[BaseClient]:
            cls._registry[source] = client_cls
            return client_cls

        return decorator

    @classmethod
    def create_clients(
        cls,
        sources: list[PriceSource],
        http_client: httpx.AsyncClient,
    ) -> list[BaseClient]:
        """주어진 소스 목록에 해당하는 client 인스턴스를 순서대로 반환한다.

        등록되지 않은 소스는 건너뛴다 (로깅).
        """
        import logging

        logger = logging.getLogger("price.factory")
        clients: list[BaseClient] = []

        for source in sources:
            client_cls = cls._registry.get(source)
            if client_cls is None:
                logger.warning(
                    "ClientFactory: %s에 등록된 client가 없습니다", source.value
                )
                continue
            clients.append(client_cls(http_client=http_client))

        return clients

    @classmethod
    def get_registered_sources(cls) -> list[PriceSource]:
        """현재 등록된 모든 소스 목록."""
        return list(cls._registry.keys())

    @classmethod
    def is_registered(cls, source: PriceSource) -> bool:
        return source in cls._registry
