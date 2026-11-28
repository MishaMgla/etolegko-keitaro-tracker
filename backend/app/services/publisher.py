"""Публикация потока: T1, проверка, PUT, подтверждение и исходы без неоднозначности.

`confirm` и `finish` общие с `services.recovery`: без `session` они открывают свою `write_tx`,
с `session` работают внутри переданной транзакции.
"""

import uuid
from collections.abc import AsyncIterator, Awaitable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app import clock, db, errors
from app.errors import DomainError, FieldError, LockBusy, ReadonlyReason
from app.keitaro.errors import KeitaroError, KeitaroNotFound, KeitaroValidationError
from app.keitaro.provider import get_client
from app.keitaro.schemas import KOfferBinding
from app.locks import campaign_locks
from app.logging import get_logger, sanitize
from app.models import Campaign, OperationLog, Stream, StreamEvent, StreamOffer, StreamPush
from app.observability import get_request_id
from app.queries import find_pending, load_bindings, load_campaign, load_stream
from app.services import snapshot
from app.services.merge import BindingState
from app.services.notices import Notice
from app.services.push_decision import BeforePutDecision, check_raw, decide_before_put
from app.services.snapshot import OfferTriple, Snapshot

_logger = get_logger(__name__)

# Тексты `stream_pushes.error_detail`: их видит пользователь в `last_push_error`.
_ERROR_DETAILS = {
    "push_conflict": "Поток изменён в Keitaro: нажмите «Получить потоки»",
    "stream_deleted": "Поток удалён в Keitaro",
    "stream_invalid": "Состояние потока в Keitaro не поддерживается",
    "keitaro_unavailable": "Keitaro недоступен: публикацию можно повторить",
    "keitaro_auth_failed": "Keitaro отклонил API-ключ",
    "keitaro_error": "Keitaro вернул ошибку",
    "offer_rejected": "Keitaro отклонил оффер",
    "push_interrupted": "Публикация прервана до отправки изменений",
}
_DUPLICATES_DETAIL = "В потоке Keitaro есть повторяющиеся офферы"
_OTHER_FAILURE_DETAIL = "Публикация не выполнена"


@dataclass(frozen=True)
class PushResult:
    stream_id: int
    # recovered — подтверждено через восстановление.
    status: Literal["confirmed", "recovered", "noop"]
    notices: list[Notice]


@dataclass(frozen=True)
class _Attempt:
    """Всё, что T1 передаёт дальше: после неё поток читать из БД незачем — правки заблокированы."""

    push_id: int
    stream_id: int
    base: tuple[OfferTriple, ...]
    snapshot: Snapshot


async def push(stream_id: int, confirm_empty: bool) -> PushResult:
    """Опубликовать черновик потока. Под блокировкой кампании; занята — 409 без ожидания."""
    async with db.read_session() as s:
        stream = await load_stream(s, stream_id)
    if stream is None:
        raise errors.stream_not_found(stream_id)
    try:
        await campaign_locks.try_acquire(stream.campaign_id)
    except LockBusy:
        raise errors.push_in_progress() from None
    try:
        return await _push_locked(stream_id, confirm_empty)
    finally:
        campaign_locks.release(stream.campaign_id)


async def _push_locked(stream_id: int, confirm_empty: bool) -> PushResult:
    async with db.read_session() as s:
        abandoned = await find_pending(s, stream_id)
    if abandoned is not None:
        # Блокировка наша, значит эту публикацию никто не выполняет: сначала разбираем её.
        return await _recover(abandoned.id)
    attempt = await _open_attempt(stream_id, confirm_empty)
    if attempt is None:
        return PushResult(stream_id, "noop", [])
    try:
        return await _publish(attempt)
    finally:
        campaign_locks.in_flight_pushes.discard(attempt.push_id)


async def _open_attempt(stream_id: int, confirm_empty: bool) -> _Attempt | None:
    """T1: проверить поток, снять снимок и записать `pending`; None — публиковать нечего.

    Транзакция закрывается до первого обращения к Keitaro.
    """
    push_id: int | None = None
    try:
        async with db.write_tx() as s:
            stream = await load_stream(s, stream_id)
            if stream is None:
                raise errors.stream_not_found(stream_id)
            await _ensure_publishable(s, stream)
            rows = [_binding_state(row) for row in await load_bindings(s, stream_id)]
            snap = snapshot.build(rows)
            problems = snapshot.validate(snap, confirm_empty, stream.has_duplicates)
            if problems:
                raise _validation_failure(problems, snap)
            if not any(_is_dirty(row) for row in rows):
                return None
            record = StreamPush(
                stream_id=stream_id,
                status="pending",
                snapshot=_snapshot_json(snap),
                request_id=get_request_id() or str(uuid.uuid4()),
                created_at=clock.now(),
            )
            s.add(record)
            await s.flush()
            push_id = record.id
            # До коммита: иначе читатель успел бы увидеть `pending` «брошенной».
            campaign_locks.in_flight_pushes.add(push_id)
    except BaseException:
        if push_id is not None:
            campaign_locks.in_flight_pushes.discard(push_id)
        raise
    return _Attempt(push_id=record.id, stream_id=stream_id, base=_base_offers(rows), snapshot=snap)


async def _ensure_publishable(s: AsyncSession, stream: Stream) -> None:
    """Те же правила, что у локальных действий редактора (`ensure_editable`)."""
    if stream.schema != "landings":
        raise errors.not_offer_stream()
    reason = _readonly_reason(stream, await load_campaign(s, stream.campaign_id))
    if reason is not None:
        raise errors.stream_readonly(reason)
    if await find_pending(s, stream.id) is not None:
        raise errors.push_in_progress()


def _readonly_reason(stream: Stream, campaign: Campaign | None) -> ReadonlyReason | None:
    if stream.deleted_in_keitaro:
        return "deleted_in_keitaro"
    if campaign is not None and campaign.deleted_in_keitaro:
        return "campaign_deleted"
    if stream.has_duplicates:
        return "has_duplicates"
    if stream.invalid_remote_state:
        return "invalid_remote_state"
    return None


def _binding_state(row: StreamOffer) -> BindingState:
    return BindingState(
        offer_id=row.offer_id,
        sort_order=row.sort_order,
        offer_name=row.offer_name,
        status=row.status,
        share=row.share,
        pinned=row.pinned,
        base_status=row.base_status,
        base_share=row.base_share,
        base_pinned=row.base_pinned,
    )


def _is_dirty(row: BindingState) -> bool:
    return (row.status, row.share, row.pinned) != (row.base_status, row.base_share, row.base_pinned)


def _base_offers(rows: Sequence[BindingState]) -> tuple[OfferTriple, ...]:
    """Список офферов, который по нашим данным сейчас стоит в Keitaro."""
    return tuple(
        (row.offer_id, row.base_status, row.base_share)
        for row in rows
        if row.base_status in ("active", "disabled")
    )


def _validation_failure(problems: list[FieldError], snap: Snapshot) -> DomainError:
    """Ошибки `snapshot.validate` → 422; у суммы и пустого списка — собственные коды."""
    codes = [problem["field"] for problem in problems]
    if codes == ["invalid_share_sum"]:
        return errors.invalid_share_sum(sum(share for _, state, share in snap.offers if state == "active"))
    if codes == ["empty_push_not_confirmed"]:
        return errors.empty_push_not_confirmed()
    return errors.validation_error(problems)


def _snapshot_json(snap: Snapshot) -> dict[str, Any]:
    """Формат колонки `stream_pushes.snapshot` (`02-data-model.md`)."""
    return {
        "offers": [
            {"offer_id": offer_id, "state": state, "share": share} for offer_id, state, share in snap.offers
        ],
        "removed": sorted(snap.removed),
        "pins": {str(offer_id): pinned for offer_id, pinned in snap.pins.items()},
        "pin_only": snap.pin_only,
    }


async def _publish(attempt: _Attempt) -> PushResult:
    """Всё после T1: каждый выход — статус попытки, передача в `recovery` или причина на `pending`."""
    push_id = attempt.push_id
    async with _failing_if_interrupted(push_id):
        decision = await _check_remote(attempt)
        # Pin есть только у нас, а применённое отправлять незачем.
        send = decision == "proceed" and not attempt.snapshot.pin_only
        if send:
            # До отправки: после падения процесса посреди PUT он должен быть посчитан.
            await _count_put(push_id)

    async with _ambiguous_if_interrupted(push_id):
        outcome = await _send_snapshot(attempt) if send else "applied"
        if outcome == "applied":
            return await confirm(push_id)
    # Вне блока: дальше состоянием попытки управляет восстановление.
    return await _recover(push_id)


@asynccontextmanager
async def _failing_if_interrupted(push_id: int) -> AsyncIterator[None]:
    """Фаза до PUT: непредвиденное прерывание — тоже `failed`, ведь ничего не отправлено.

    `DomainError` — уже оформленный исход.
    """
    try:
        yield
    except DomainError:
        raise
    except BaseException:
        await _best_effort(push_id, finish(push_id, "failed", "push_interrupted"))
        raise


@asynccontextmanager
async def _ambiguous_if_interrupted(push_id: int) -> AsyncIterator[None]:
    """PUT и подтверждение: после непредвиденного прерывания исход разберёт восстановление.

    Сюда же попадает сбой SQLite при подтверждении: попытка остаётся `pending`.
    """
    try:
        yield
    except DomainError:
        raise
    except BaseException:
        await _best_effort(push_id, mark_ambiguous(push_id))
        raise


async def _best_effort(push_id: int, write: Awaitable[None]) -> None:
    """Записать состояние попытки, не подменяя ошибку, из-за которой это понадобилось.

    Если не удалось, `pending` остаётся «брошенной» и разбирается восстановлением.
    """
    try:
        await write
    except Exception:
        _logger.error("push_state_not_saved", push_id=push_id, exc_info=True)


async def _check_remote(attempt: _Attempt) -> BeforePutDecision:
    """GET потока перед PUT. Возвращает `proceed` или `already_applied`; остальное — ошибка."""
    push_id = attempt.push_id
    try:
        remote = await get_client().get_stream(attempt.stream_id)
    except KeitaroNotFound:
        raise await _stream_deleted(push_id) from None
    except KeitaroError as error:
        # Ничего не отправляли: любая ошибка GET — просто неудача, публикацию можно повторить.
        await finish(push_id, "failed", error.code)
        raise _keitaro_failure(error) from error

    if remote.id != attempt.stream_id:
        await finish(push_id, "failed", "keitaro_error")
        raise errors.keitaro_error()

    raw = remote.to_raw()
    problems = check_raw(raw)
    if problems:
        # До сравнения множеств: дублей оно не замечает, а на неверной форме падает.
        await finish(push_id, "failed", "stream_invalid", flag_stream=problems)
        raise errors.stream_readonly("has_duplicates" if "duplicates" in problems else "invalid_remote_state")

    decision = decide_before_put(raw.offers, attempt.base, attempt.snapshot)
    if decision == "conflict":
        await finish(push_id, "conflict", "push_conflict")
        raise errors.push_conflict()
    return decision


async def _count_put(push_id: int) -> None:
    async with db.write_tx() as s:
        await s.execute(
            update(StreamPush)
            .where(StreamPush.id == push_id, StreamPush.status == "pending")
            .values(put_count=StreamPush.put_count + 1)
        )


async def _send_snapshot(attempt: _Attempt) -> Literal["applied", "ambiguous"]:
    """PUT списка из снимка. `ambiguous` — исход неизвестен; отказ без применения — ошибка."""
    push_id = attempt.push_id
    offers = [
        KOfferBinding.model_validate({"offer_id": offer_id, "state": state, "share": share})
        for offer_id, state, share in attempt.snapshot.offers
    ]
    try:
        remote = await get_client().replace_stream_offers(attempt.stream_id, offers)
    except KeitaroNotFound:
        raise await _stream_deleted(push_id) from None
    except KeitaroValidationError as error:
        if error.offer_id is None and error.status != 406:
            # Подсвечивать нечего: обычный отказ Keitaro.
            await finish(push_id, "failed", error.code)
            raise _keitaro_failure(error) from error
        await finish(push_id, "failed", "offer_rejected", offer_id=error.offer_id)
        if error.offer_id is None:
            raise DomainError("offer_rejected", 409, "Keitaro отклонил оффер", {"offer_id": None}) from error
        raise errors.offer_rejected(error.offer_id) from error
    except KeitaroError as error:
        if error.may_have_applied:
            await mark_ambiguous(push_id)
            return "ambiguous"
        # `KeitaroUnavailable` (запрос не ушёл), 401/403 и прочие отказы.
        await finish(push_id, "failed", error.code)
        raise _keitaro_failure(error) from error
    raw = remote.to_raw()
    if (
        remote.id != attempt.stream_id
        or check_raw(raw)
        or snapshot.as_set(raw.offers) != snapshot.as_set(attempt.snapshot.offers)
    ):
        await mark_ambiguous(push_id)
        return "ambiguous"
    return "applied"


async def _stream_deleted(push_id: int) -> DomainError:
    await finish(push_id, "failed", "stream_deleted", mark_stream_deleted=True)
    return errors.stream_readonly("deleted_in_keitaro")


def _keitaro_failure(error: KeitaroError) -> DomainError:
    """Ошибка клиента → 502 с тем же кодом, что записан в попытку."""
    factories = {
        "keitaro_unavailable": errors.keitaro_unavailable,
        "keitaro_auth_failed": errors.keitaro_auth_failed,
    }
    factory = factories.get(error.code, errors.keitaro_error)
    return factory(error.status, error.message)


async def _recover(push_id: int) -> PushResult:
    # Импорт внутри функции: `recovery` сам импортирует этот модуль.
    from app.services import recovery

    return await recovery.recover(push_id)


async def confirm(push_id: int, *, session: AsyncSession | None = None) -> PushResult:
    """T2: Keitaro содержит снимок — он становится базой. Всё одной транзакцией.

    Черновик не меняется: пока публикация `pending`, он равен снимку.
    """
    if session is None:
        async with db.write_tx() as own:
            return await confirm(push_id, session=own)

    record = await _close_pending(session, push_id, status="confirmed")
    stream = await session.get_one(Stream, record.stream_id)
    rows = await load_bindings(session, stream.id)
    now = clock.now()
    before = _base_shares(rows)
    _rebase(rows, record.snapshot, now)
    after = _base_shares(rows)
    shares_changed = before != after
    stream.normalize_pending = False
    stream.last_pushed_at = now
    session.add(
        StreamEvent(
            stream_id=stream.id,
            kind="push",
            scope="published",
            shares_before=before if shares_changed else None,
            shares_after=after if shares_changed else None,
            details={"push_id": record.id, "pin_only": record.snapshot["pin_only"]},
            request_id=get_request_id() or record.request_id,
            created_at=now,
        )
    )
    _log_operation(session, "push", stream, record, ok=True, details={})
    await session.flush()
    return PushResult(stream.id, "confirmed", [])


def _base_shares(rows: Sequence[StreamOffer]) -> dict[str, int]:
    """Доли базы в формате `stream_events`; у неопубликованной и удалённой строки — 0."""
    return {str(row.offer_id): row.base_share for row in rows}


def _rebase(rows: Sequence[StreamOffer], saved: dict[str, Any], now: datetime) -> None:
    """База привязок := снимок из `stream_pushes.snapshot`."""
    published = {offer["offer_id"]: (offer["state"], offer["share"]) for offer in saved["offers"]}
    removed = set(saved["removed"])
    for row in rows:
        if row.offer_id in published:
            status, share = published[row.offer_id]
            # Pin есть только у активной строки (CHECK `base_inactive_not_pinned`).
            pinned = status == "active" and bool(saved["pins"].get(str(row.offer_id)))
        elif row.offer_id in removed:
            status, share, pinned = "removed", 0, False
        else:
            continue
        if (row.base_status, row.base_share, row.base_pinned) != (status, share, pinned):
            row.base_status, row.base_share, row.base_pinned = status, share, pinned
            row.updated_at = now


async def finish(
    push_id: int,
    status: Literal["failed", "conflict"],
    code: str | None,
    *,
    session: AsyncSession | None = None,
    offer_id: int | None = None,
    flag_stream: Sequence[str] | None = None,
    mark_stream_deleted: bool = False,
) -> None:
    """Закрыть публикацию без подтверждения. Ошибку для клиента поднимает вызывающий.

    `flag_stream` — коды проблем из `check_raw`: поток становится доступен только для чтения.
    """
    if session is None:
        async with db.write_tx() as own:
            await finish(
                push_id,
                status,
                code,
                session=own,
                offer_id=offer_id,
                flag_stream=flag_stream,
                mark_stream_deleted=mark_stream_deleted,
            )
        return

    if code is None:
        code = "push_conflict" if status == "conflict" else "push_failed"
    problems = set(flag_stream or ())
    detail = _ERROR_DETAILS.get(code, _OTHER_FAILURE_DETAIL)
    if "duplicates" in problems:
        detail = _DUPLICATES_DETAIL
    context = {"offer_id": offer_id} if code == "offer_rejected" else None
    record = await _close_pending(
        session,
        push_id,
        status=status,
        error_code=code,
        error_detail=sanitize(detail),
        error_context=context,
    )
    stream = await session.get_one(Stream, record.stream_id)
    if mark_stream_deleted:
        stream.deleted_in_keitaro = True
    if "duplicates" in problems:
        stream.has_duplicates = True
    if problems - {"duplicates"}:
        stream.invalid_remote_state = True
    _log_operation(
        session,
        "conflict" if status == "conflict" else "push",
        stream,
        record,
        ok=False,
        details={"error_code": code, **(context or {})}
        | ({"problems": sorted(problems)} if problems else {}),
    )
    await session.flush()


async def _close_pending(s: AsyncSession, push_id: int, **values: Any) -> StreamPush:
    """Перевести `pending` в конечный статус; уже закрытую попытку не переписывает (откат)."""
    closed = await s.scalar(
        update(StreamPush)
        .where(StreamPush.id == push_id, StreamPush.status == "pending")
        .values(finished_at=clock.now(), outcome_unknown=False, **values)
        .returning(StreamPush.id)
    )
    if closed is None:
        raise RuntimeError(f"Публикация {push_id} не найдена или уже завершена")
    return await s.get_one(StreamPush, push_id, populate_existing=True)


def _log_operation(
    s: AsyncSession,
    kind: Literal["push", "conflict"],
    stream: Stream,
    record: StreamPush,
    *,
    ok: bool,
    details: dict[str, Any],
) -> None:
    """Строка `operation_log`; то же событие уходит в stdout — на случай, если транзакция не сохранится."""
    request_id = get_request_id() or record.request_id
    full = sanitize({"push_id": record.id, "put_count": record.put_count, **details})
    _logger.info("push_operation", kind=kind, ok=ok, stream_id=stream.id, request_id=request_id, **full)
    s.add(
        OperationLog(
            kind=kind,
            campaign_id=stream.campaign_id,
            stream_id=stream.id,
            ok=ok,
            request_id=request_id,
            details=full,
            created_at=clock.now(),
        )
    )


async def mark_ambiguous(push_id: int) -> None:
    """Отметить, что исход PUT неизвестен: `ambiguous_at = clock.now()`."""
    async with db.write_tx() as s:
        await s.execute(
            update(StreamPush)
            .where(StreamPush.id == push_id, StreamPush.status == "pending")
            .values(ambiguous_at=clock.now())
        )
