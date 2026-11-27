"""Редактор потоков: черновик, публикация и история."""

from typing import Annotated

from fastapi import Query

from app.api.deps import OfferId, StreamId, api_router, error_responses, stub
from app.api.schemas import PushRequest, StreamEventsPage, StreamMutationResult, StreamOfferRequest

router = api_router(tags=["streams"])

# Локальные действия не ходят в Keitaro; публикация и проверка — ходят.
_LOCAL_ERRORS = error_responses(403, 404, 409, 422)
_PUSH_ERRORS = error_responses(403, 404, 409, 422, 502)


@router.post("/api/streams/{id}/offers", response_model=StreamMutationResult, responses=_LOCAL_ERRORS)
@stub
async def add_offer(stream_id: StreamId, body: StreamOfferRequest) -> StreamMutationResult:
    """Добавить оффер в черновик потока."""
    raise NotImplementedError


@router.post(
    "/api/streams/{id}/offers/{offer_id}/remove",
    response_model=StreamMutationResult,
    responses=_LOCAL_ERRORS,
)
@stub
async def remove_offer(stream_id: StreamId, offer_id: OfferId) -> StreamMutationResult:
    """Удалить оффер из черновика."""
    raise NotImplementedError


@router.post(
    "/api/streams/{id}/offers/{offer_id}/restore",
    response_model=StreamMutationResult,
    responses=_LOCAL_ERRORS,
)
@stub
async def restore_offer(stream_id: StreamId, offer_id: OfferId) -> StreamMutationResult:
    """Вернуть удалённый оффер."""
    raise NotImplementedError


@router.post(
    "/api/streams/{id}/offers/{offer_id}/pin",
    response_model=StreamMutationResult,
    responses=_LOCAL_ERRORS,
)
@stub
async def pin_offer(stream_id: StreamId, offer_id: OfferId) -> StreamMutationResult:
    """Закрепить долю оффера."""
    raise NotImplementedError


@router.post(
    "/api/streams/{id}/offers/{offer_id}/unpin",
    response_model=StreamMutationResult,
    responses=_LOCAL_ERRORS,
)
@stub
async def unpin_offer(stream_id: StreamId, offer_id: OfferId) -> StreamMutationResult:
    """Снять закрепление доли."""
    raise NotImplementedError


@router.post("/api/streams/{id}/normalize", response_model=StreamMutationResult, responses=_LOCAL_ERRORS)
@stub
async def normalize_shares(stream_id: StreamId) -> StreamMutationResult:
    """Выровнять доли черновика."""
    raise NotImplementedError


@router.post("/api/streams/{id}/cancel", response_model=StreamMutationResult, responses=_LOCAL_ERRORS)
@stub
async def cancel_changes(stream_id: StreamId) -> StreamMutationResult:
    """Отменить изменения черновика."""
    raise NotImplementedError


@router.post("/api/streams/{id}/push", response_model=StreamMutationResult, responses=_PUSH_ERRORS)
@stub
async def push_stream(stream_id: StreamId, body: PushRequest | None = None) -> StreamMutationResult:
    """Опубликовать черновик в Keitaro."""
    raise NotImplementedError


@router.post("/api/streams/{id}/push/recheck", response_model=StreamMutationResult, responses=_PUSH_ERRORS)
@stub
async def recheck_push(stream_id: StreamId) -> StreamMutationResult:
    """Проверить незавершённую публикацию."""
    raise NotImplementedError


@router.get("/api/streams/{id}/events", response_model=StreamEventsPage, responses=error_responses(404, 422))
@stub
async def list_stream_events(
    stream_id: StreamId,
    cursor: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> StreamEventsPage:
    """История изменений потока, новые сначала."""
    raise NotImplementedError
