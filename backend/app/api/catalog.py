"""Каталог: офферы и справочники."""

from typing import Annotated

from fastapi import Query

from app.api.deps import api_router, error_responses
from app.api.schemas import CatalogResponse, OfferSearchResponse, OffersRefreshResponse, OffersStatus
from app.services import catalog

router = api_router(tags=["catalog"])


@router.get("/api/offers", response_model=OfferSearchResponse, responses=error_responses(422))
async def search_offers(
    q: Annotated[str, Query(min_length=1)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    exclude_stream_id: int | None = None,
) -> OfferSearchResponse:
    """Поиск офферов в кэше каталога."""
    items = await catalog.search_offers(q, limit, exclude_stream_id)
    status = await catalog.offers_status()
    return OfferSearchResponse(items=items, synced_at=status.synced_at)


@router.get("/api/offers/status", response_model=OffersStatus)
async def offers_status() -> OffersStatus:
    """Состояние кэша офферов."""
    return await catalog.offers_status()


@router.post("/api/offers/refresh", response_model=OffersRefreshResponse, responses=error_responses(403, 502))
async def refresh_offers() -> OffersRefreshResponse:
    """Перечитать офферы из Keitaro."""
    status = await catalog.refresh_offers()
    return OffersRefreshResponse.model_validate(status, from_attributes=True)


@router.get("/api/catalog", response_model=CatalogResponse, responses=error_responses(502))
async def get_catalog() -> CatalogResponse:
    """Домены, группы и источники трафика."""
    return await catalog.catalog_with_defaults()
