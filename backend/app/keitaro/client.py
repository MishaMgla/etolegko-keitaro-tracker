"""Клиент Keitaro — обёртка над `httpx.AsyncClient` (`docs/implementation/04-keitaro-client-and-fake.md`).

Один экземпляр на процесс: создаётся и закрывается в lifespan приложения.
"""

from typing import Protocol

import httpx

from app.keitaro.schemas import (
    KCampaign,
    KCampaignCreate,
    KDomain,
    KGroup,
    KOffer,
    KOfferBinding,
    KStream,
    KStreamCreate,
    KTrafficSource,
)


class OnCall(Protocol):
    """Наблюдатель вызова. `path_template` — шаблон вида `/streams/{id}`, длительность — в миллисекундах;
    `status` равен None, если ответа не было; `error` — санитизированный текст ошибки или None."""

    async def __call__(
        self, method: str, path_template: str, status: int | None, duration_ms: float, error: str | None
    ) -> None: ...


async def default_on_call(
    method: str, path_template: str, status: int | None, duration_ms: float, error: str | None
) -> None:
    """Лог, `meta.last_keitaro_call` (`schemas.LastKeitaroCall`) и метрика."""
    raise NotImplementedError


class KeitaroClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout: float,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        on_call: OnCall | None = None,
    ) -> None:
        self._on_call: OnCall = on_call or default_on_call
        self._http = httpx.AsyncClient(
            base_url=base_url,
            headers={"Api-Key": api_key, "Accept": "application/json"},
            timeout=httpx.Timeout(timeout, connect=5),
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def list_campaigns(self) -> list[KCampaign]:
        raise NotImplementedError

    async def get_campaign(self, campaign_id: int) -> KCampaign:
        raise NotImplementedError

    async def create_campaign(self, payload: KCampaignCreate) -> KCampaign:
        raise NotImplementedError

    async def delete_campaign(self, campaign_id: int) -> None:
        raise NotImplementedError

    async def list_streams(self, campaign_id: int) -> list[KStream]:
        raise NotImplementedError

    async def get_stream(self, stream_id: int) -> KStream:
        raise NotImplementedError

    async def create_stream(self, payload: KStreamCreate) -> KStream:
        raise NotImplementedError

    async def replace_stream_offers(self, stream_id: int, offers: list[KOfferBinding]) -> KStream:
        """PUT `{"offers": [...]}`: список заменяется целиком."""
        raise NotImplementedError

    async def list_offers(self) -> list[KOffer]:
        raise NotImplementedError

    async def list_groups(self, type_: str = "campaigns") -> list[KGroup]:
        raise NotImplementedError

    async def list_domains(self) -> list[KDomain]:
        raise NotImplementedError

    async def list_traffic_sources(self) -> list[KTrafficSource]:
        raise NotImplementedError
