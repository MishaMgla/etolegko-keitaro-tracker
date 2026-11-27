"""Каталог: кэш офферов в БД и справочники Keitaro в памяти процесса."""

import asyncio

from app.api.schemas import (
    CatalogDefaults,
    CatalogResponse,
    OfferSearchResponse,
    OffersRefreshResponse,
    OffersStatusResponse,
)


async def refresh_offers() -> OffersRefreshResponse:
    """Перечитать офферы из Keitaro; при ошибке кэш сохраняется."""
    raise NotImplementedError


async def search_offers(q: str, limit: int = 20, exclude_stream_id: int | None = None) -> OfferSearchResponse:
    raise NotImplementedError


async def offers_status() -> OffersStatusResponse:
    raise NotImplementedError


async def get_catalog() -> CatalogResponse:
    raise NotImplementedError


async def defaults() -> CatalogDefaults:
    """Домен, группа и источник трафика по умолчанию для новой кампании."""
    raise NotImplementedError


def warmup_in_background() -> asyncio.Task[None] | None:
    """Хук lifespan: фоновое наполнение кэша. Возвращённую задачу приложение отменяет при остановке."""
    return None


def clear_cache() -> None:
    """Сбросить кэши в памяти процесса."""
    raise NotImplementedError
