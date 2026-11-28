"""Редактор потоков: черновик, публикация и история."""

from collections.abc import Awaitable
from typing import Annotated

from fastapi import Query

from app import metrics
from app.api.deps import OfferId, StreamId, api_router, error_responses
from app.api.schemas import EventsPage, PushRequest, StreamMutationResult, StreamOfferRequest
from app.db import read_session
from app.errors import DomainError
from app.services import editor, publisher, recovery, views

router = api_router(tags=["streams"])

# Локальные действия не ходят в Keitaro; публикация и проверка — ходят.
_LOCAL_ERRORS = error_responses(403, 404, 409, 422)
_PUSH_ERRORS = error_responses(403, 404, 409, 422, 502)
_NOT_AN_ATTEMPT = frozenset(
    {
        "push_settling",
        "push_in_progress",
        "nothing_to_recheck",
        "stream_not_found",
        "not_offer_stream",
        "empty_push_not_confirmed",
        "invalid_share_sum",
    }
)


@router.post("/api/streams/{id}/offers", response_model=StreamMutationResult, responses=_LOCAL_ERRORS)
async def add_offer(stream_id: StreamId, body: StreamOfferRequest) -> StreamMutationResult:
    """Добавить оффер в черновик потока."""
    return await _mutation_result(await editor.add_offer(stream_id, body.offer_id))


@router.post(
    "/api/streams/{id}/offers/{offer_id}/remove",
    response_model=StreamMutationResult,
    responses=_LOCAL_ERRORS,
)
async def remove_offer(stream_id: StreamId, offer_id: OfferId) -> StreamMutationResult:
    """Удалить оффер из черновика."""
    return await _mutation_result(await editor.remove_offer(stream_id, offer_id))


@router.post(
    "/api/streams/{id}/offers/{offer_id}/restore",
    response_model=StreamMutationResult,
    responses=_LOCAL_ERRORS,
)
async def restore_offer(stream_id: StreamId, offer_id: OfferId) -> StreamMutationResult:
    """Вернуть удалённый оффер."""
    return await _mutation_result(await editor.restore_offer(stream_id, offer_id))


@router.post(
    "/api/streams/{id}/offers/{offer_id}/pin",
    response_model=StreamMutationResult,
    responses=_LOCAL_ERRORS,
)
async def pin_offer(stream_id: StreamId, offer_id: OfferId) -> StreamMutationResult:
    """Закрепить долю оффера."""
    return await _mutation_result(await editor.pin(stream_id, offer_id))


@router.post(
    "/api/streams/{id}/offers/{offer_id}/unpin",
    response_model=StreamMutationResult,
    responses=_LOCAL_ERRORS,
)
async def unpin_offer(stream_id: StreamId, offer_id: OfferId) -> StreamMutationResult:
    """Снять закрепление доли."""
    return await _mutation_result(await editor.unpin(stream_id, offer_id))


@router.post("/api/streams/{id}/normalize", response_model=StreamMutationResult, responses=_LOCAL_ERRORS)
async def normalize_shares(stream_id: StreamId) -> StreamMutationResult:
    """Выровнять доли черновика."""
    return await _mutation_result(await editor.normalize(stream_id))


@router.post("/api/streams/{id}/cancel", response_model=StreamMutationResult, responses=_LOCAL_ERRORS)
async def cancel_changes(stream_id: StreamId) -> StreamMutationResult:
    """Отменить изменения черновика."""
    return await _mutation_result(await editor.cancel(stream_id))


@router.post("/api/streams/{id}/push", response_model=StreamMutationResult, responses=_PUSH_ERRORS)
async def push_stream(stream_id: StreamId, body: PushRequest | None = None) -> StreamMutationResult:
    """Опубликовать черновик в Keitaro."""
    result = await _counted(publisher.push(stream_id, body.confirm_empty if body else False))
    async with read_session() as session:
        return StreamMutationResult(
            stream=await views.stream_view(session, result.stream_id), notices=result.notices
        )


@router.post("/api/streams/{id}/push/recheck", response_model=StreamMutationResult, responses=_PUSH_ERRORS)
async def recheck_push(stream_id: StreamId) -> StreamMutationResult:
    """Проверить незавершённую публикацию."""
    result = await _counted(recovery.recheck(stream_id))
    async with read_session() as session:
        return StreamMutationResult(
            stream=await views.stream_view(session, result.stream_id), notices=result.notices
        )


@router.get("/api/streams/{id}/events", response_model=EventsPage, responses=error_responses(404, 422))
async def list_stream_events(
    stream_id: StreamId,
    cursor: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> EventsPage:
    """История изменений потока, новые сначала."""
    return await editor.list_events(stream_id, cursor, limit)


async def _counted(attempt: Awaitable[publisher.PushResult]) -> publisher.PushResult:
    """Выполнить публикацию или проверку и учесть её исход в `editor_push_total`.

    Отказы до самой попытки (занято, нечего проверять, ошибка входа) исходом публикации не считаются,
    как и публикация без изменений.
    """
    try:
        result = await attempt
    except DomainError as error:
        if error.code == "push_conflict":
            metrics.inc_push("conflict")
        elif error.code == "push_outcome_unknown":
            metrics.inc_push("outcome_unknown")
        elif error.code not in _NOT_AN_ATTEMPT:
            metrics.inc_push("failed")
        raise
    except Exception:
        metrics.inc_push("failed")
        raise
    if result.status != "noop":
        metrics.inc_push("recovered" if result.status == "recovered" else "ok")
    return result


async def _mutation_result(result: editor.EditorResult) -> StreamMutationResult:
    async with read_session() as session:
        return StreamMutationResult(
            stream=await views.stream_view(session, result.stream_id), notices=result.notices
        )
