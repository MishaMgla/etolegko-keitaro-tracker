"""Каталог: кэш офферов в БД и справочники Keitaro в памяти процесса."""

from fastapi import FastAPI

from app.api.schemas import CatalogResponse, OfferItem, OffersStatus


async def refresh_offers() -> OffersStatus:
    """Перечитать офферы из Keitaro; при ошибке кэш сохраняется."""
    raise NotImplementedError


async def ensure_offers_fresh() -> None:
    """Обновить кэш, если он старше `OFFERS_CACHE_TTL_SECONDS`."""
    raise NotImplementedError


def warmup_in_background(app: FastAPI) -> None:
    """Хук lifespan: фоновое наполнение кэша.

    Запущенную задачу сразу регистрирует через `services.background.register` — приложение отменит её
    при остановке.
    """


async def search_offers(q: str, limit: int, exclude_stream_id: int | None) -> list[OfferItem]:
    """Поиск в кэше; офферы потока `exclude_stream_id` исключаются до применения `limit`."""
    raise NotImplementedError


async def offers_status() -> OffersStatus:
    raise NotImplementedError


async def catalog_with_defaults() -> CatalogResponse:
    """Справочники Keitaro и значения по умолчанию для новой кампании."""
    raise NotImplementedError


def clear_cache() -> None:
    """Сбросить кэши в памяти процесса."""
    raise NotImplementedError
