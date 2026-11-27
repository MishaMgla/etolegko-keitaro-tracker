"""Каталог: офферы и справочники."""

from typing import Annotated

from fastapi import Query

from app.api.deps import api_router, error_responses, stub
from app.api.schemas import CatalogResponse, OfferSearchResponse, OffersRefreshResponse, OffersStatusResponse

router = api_router(tags=["catalog"])


@router.get("/api/offers", response_model=OfferSearchResponse, responses=error_responses(422))
@stub
async def search_offers(
    q: Annotated[str, Query(min_length=1)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    exclude_stream_id: int | None = None,
) -> OfferSearchResponse:
    """Поиск офферов в кэше каталога."""
    raise NotImplementedError


@router.get("/api/offers/status", response_model=OffersStatusResponse)
@stub
async def offers_status() -> OffersStatusResponse:
    """Состояние кэша офферов."""
    raise NotImplementedError


@router.post("/api/offers/refresh", response_model=OffersRefreshResponse, responses=error_responses(403, 502))
@stub
async def refresh_offers() -> OffersRefreshResponse:
    """Перечитать офферы из Keitaro."""
    raise NotImplementedError


@router.get("/api/catalog", response_model=CatalogResponse, responses=error_responses(502))
@stub
async def get_catalog() -> CatalogResponse:
    """Домены, группы и источники трафика."""
    raise NotImplementedError
