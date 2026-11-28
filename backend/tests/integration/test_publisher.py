"""Публикация: обычный путь и все исходы без неоднозначности (`docs/plan/features.md`, «Push»).

Keitaro — строгий respx-мок; `recovery.recover` подменён и только считает вызовы.
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app import db as database
from app import errors
from app.config import Settings
from app.errors import DomainError, LockBusy
from app.keitaro.client import KeitaroClient
from app.keitaro.provider import set_client
from app.locks import campaign_locks
from app.models import OperationLog, Stream, StreamEvent, StreamOffer, StreamPush
from app.queries import find_pending, load_bindings
from app.services import publisher, recovery
from app.services.publisher import PushResult
from tests import factories
from tests.helpers import ManualClock, count_rows
from tests.keitaro_mock import KeitaroMock, mock_get_stream, mock_put_stream, stream_payload

CAMPAIGN_ID = 1000
STREAM_ID = 5000
RECOVERED = PushResult(STREAM_ID, "recovered", [])


@pytest.fixture(autouse=True)
async def keitaro_client(
    settings: Settings, db: Path, keitaro_mock: KeitaroMock, clock: ManualClock
) -> AsyncIterator[KeitaroClient]:
    """Клиент процесса поверх мока: сервис берёт его из `provider`, а не аргументом."""
    client = KeitaroClient(
        settings.keitaro_base_url,
        settings.keitaro_api_key.get_secret_value(),
        settings.keitaro_timeout_seconds,
    )
    set_client(client)
    try:
        yield client
    finally:
        set_client(None)
        await client.aclose()


@pytest.fixture(autouse=True)
def recover_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Подмена `recovery.recover` (W3-01): запоминает ID публикаций."""
    calls: list[int] = []

    async def fake_recover(push_id: int) -> PushResult:
        calls.append(push_id)
        return RECOVERED

    monkeypatch.setattr(recovery, "recover", fake_recover)
    return calls


async def domain_error(stream_id: int = STREAM_ID, confirm_empty: bool = False) -> DomainError:
    """Push, который обязан закончиться доменной ошибкой."""
    with pytest.raises(DomainError) as caught:
        await publisher.push(stream_id, confirm_empty)
    return caught.value


async def all_pushes_count() -> int:
    async with database.read_session() as s:
        return await count_rows(s, StreamPush)


# --- Блокировка и брошенная публикация ---


async def test_unknown_stream_is_404(keitaro_mock: KeitaroMock) -> None:
    error = await domain_error(999)

    assert (error.code, error.http_status) == ("stream_not_found", 404)
    assert keitaro_mock.calls == []


async def test_busy_lock_is_push_in_progress(keitaro_mock: KeitaroMock, recover_calls: list[int]) -> None:
    async with database.write_tx() as s:
        await factories.make_stream_with_offers(s)

    async with campaign_locks.holding(CAMPAIGN_ID):
        error = await domain_error()

    assert (error.code, error.http_status) == ("push_in_progress", 409)
    assert keitaro_mock.calls == []
    assert recover_calls == []
    assert await all_pushes_count() == 0


async def test_abandoned_pending_goes_to_recovery(
    keitaro_mock: KeitaroMock, recover_calls: list[int]
) -> None:
    async with database.write_tx() as s:
        await factories.make_stream_with_offers(s)
        abandoned = await factories.make_pending_push(s, STREAM_ID)

    result = await publisher.push(STREAM_ID, False)

    assert result == RECOVERED
    assert recover_calls == [abandoned.id]
    assert await all_pushes_count() == 1
    assert keitaro_mock.calls == []
    # Блокировка освобождена.
    async with campaign_locks.holding(CAMPAIGN_ID):
        pass


# --- T1: проверки, снимок и «нечего публиковать» ---


async def seed_draft(*rows: tuple[int, int, int]) -> None:
    """Поток 5000 с активными офферами `(offer_id, доля в черновике, доля в базе)`."""
    async with database.write_tx() as s:
        await factories.make_stream(s)
        for offer_id, share, base_share in rows:
            await factories.make_binding(s, STREAM_ID, offer_id, share=share, base_share=base_share)


async def assert_nothing_sent(keitaro_mock: KeitaroMock) -> None:
    assert keitaro_mock.calls == []
    assert await all_pushes_count() == 0
    assert campaign_locks.in_flight_pushes == set()


async def test_clean_draft_is_noop(keitaro_mock: KeitaroMock) -> None:
    async with database.write_tx() as s:
        await factories.make_stream_with_offers(s)

    result = await publisher.push(STREAM_ID, False)

    assert result == PushResult(STREAM_ID, "noop", [])
    await assert_nothing_sent(keitaro_mock)


@pytest.mark.parametrize("base_share", [50, 40], ids=["dirty", "white"])
async def test_share_sum_90_is_rejected(keitaro_mock: KeitaroMock, base_share: int) -> None:
    await seed_draft((18001, 50, 50), (18002, 40, base_share))

    error = await domain_error()

    assert (error.code, error.http_status) == ("invalid_share_sum", 422)
    assert error.context == {"active_share_sum": 90}
    await assert_nothing_sent(keitaro_mock)


async def test_empty_stream_requires_confirmation(keitaro_mock: KeitaroMock) -> None:
    async with database.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, STREAM_ID, 18001, status="removed")

    error = await domain_error()

    assert (error.code, error.http_status) == ("empty_push_not_confirmed", 422)
    await assert_nothing_sent(keitaro_mock)


@pytest.mark.parametrize(
    ("stream_fields", "code", "reason"),
    [
        ({"schema": "redirect"}, "not_offer_stream", None),
        ({"deleted_in_keitaro": True}, "stream_readonly", "deleted_in_keitaro"),
        ({"has_duplicates": True}, "stream_readonly", "has_duplicates"),
        ({"invalid_remote_state": True}, "stream_readonly", "invalid_remote_state"),
    ],
)
async def test_uneditable_stream_is_not_published(
    keitaro_mock: KeitaroMock, stream_fields: dict[str, object], code: str, reason: str | None
) -> None:
    async with database.write_tx() as s:
        await factories.make_stream(s, **stream_fields)

    error = await domain_error()

    assert (error.code, error.http_status) == (code, 409)
    assert error.context.get("reason") == reason
    await assert_nothing_sent(keitaro_mock)


async def test_deleted_campaign_is_not_published(keitaro_mock: KeitaroMock) -> None:
    async with database.write_tx() as s:
        await factories.make_campaign(s, deleted_in_keitaro=True)
        await factories.make_stream(s)

    error = await domain_error()

    assert error.context == {"reason": "campaign_deleted"}
    await assert_nothing_sent(keitaro_mock)


# --- Фаза GET: ничего не отправлено ---

# Черновик по умолчанию: оффер 18003 добавлен, доли пересчитаны (`seed_added_offer`).
BASE = [(18001, "active", 50), (18002, "active", 50)]
DRAFT = [(18001, "active", 34), (18002, "active", 33), (18003, "active", 33)]


async def seed_added_offer() -> None:
    """Жёлтый поток: база 50/50, локально добавлен 18003 → 34/33/33."""
    async with database.write_tx() as s:
        await factories.make_stream(s)
        await factories.make_binding(s, STREAM_ID, 18001, share=34, base_share=50)
        await factories.make_binding(s, STREAM_ID, 18002, share=33, base_share=50)
        await factories.make_binding(s, STREAM_ID, 18003, share=33, base_status="none")


async def only_push() -> StreamPush:
    async with database.read_session() as s:
        return (await s.scalars(select(StreamPush))).one()


async def load_state() -> tuple[Stream, list[StreamOffer]]:
    async with database.read_session() as s:
        return await s.get_one(Stream, STREAM_ID), await load_bindings(s, STREAM_ID)


def draft_and_base(rows: list[StreamOffer]) -> list[tuple[object, ...]]:
    return [
        (r.offer_id, r.status, r.share, r.pinned, r.base_status, r.base_share, r.base_pinned) for r in rows
    ]


async def operations() -> list[OperationLog]:
    async with database.read_session() as s:
        return list(await s.scalars(select(OperationLog).order_by(OperationLog.id)))


async def assert_closed(status: str, error_code: str, *, put_count: int = 0) -> StreamPush:
    """Попытка закрыта без подтверждения: статус, причина, журнал; база и события не тронуты."""
    record = await only_push()
    assert (record.status, record.error_code, record.put_count) == (status, error_code, put_count)
    assert record.error_detail
    assert record.finished_at is not None
    assert record.ambiguous_at is None
    assert campaign_locks.in_flight_pushes == set()
    [entry] = await operations()
    assert (entry.kind, entry.ok) == ("conflict" if status == "conflict" else "push", False)
    assert (entry.campaign_id, entry.stream_id) == (CAMPAIGN_ID, STREAM_ID)
    assert entry.details is not None and entry.details["error_code"] == error_code
    async with database.read_session() as s:
        assert await find_pending(s, STREAM_ID) is None
        assert await count_rows(s, StreamEvent) == 0
    return record


async def test_conflict_keeps_draft(keitaro_mock: KeitaroMock) -> None:
    await seed_added_offer()
    _, before = await load_state()
    changed = [(18001, "active", 60), (18002, "active", 40)]
    mock_get_stream(keitaro_mock, stream_payload(offers=changed))

    error = await domain_error()

    assert (error.code, error.http_status) == ("push_conflict", 409)
    await assert_closed("conflict", "push_conflict")
    stream, rows = await load_state()
    assert draft_and_base(rows) == draft_and_base(before)
    assert not stream.deleted_in_keitaro and not stream.invalid_remote_state
    assert keitaro_mock.calls == [("GET", "/streams/5000")]


async def test_get_404_marks_stream_deleted(keitaro_mock: KeitaroMock) -> None:
    await seed_added_offer()
    keitaro_mock.get("/streams/5000").respond(404, json={"error": "Not found"})

    error = await domain_error()

    assert (error.code, error.context) == ("stream_readonly", {"reason": "deleted_in_keitaro"})
    await assert_closed("failed", "stream_deleted")
    stream, _ = await load_state()
    assert stream.deleted_in_keitaro
    assert keitaro_mock.calls == [("GET", "/streams/5000")]


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx.Response(500, json={"error": "boom"}), "keitaro_error"),
        (httpx.Response(401, json={"error": "bad key"}), "keitaro_auth_failed"),
        (httpx.Response(200, text="<html>"), "keitaro_error"),
        (httpx.ReadTimeout("timeout"), "keitaro_unavailable"),
        (httpx.ConnectError("refused"), "keitaro_unavailable"),
    ],
    ids=["500", "401", "not-json", "timeout", "connect"],
)
async def test_get_failure_unblocks_edits(
    keitaro_mock: KeitaroMock,
    recover_calls: list[int],
    response: httpx.Response | Exception,
    code: str,
) -> None:
    await seed_added_offer()
    route = keitaro_mock.get("/streams/5000")
    if isinstance(response, httpx.Response):
        route.mock(return_value=response)
    else:
        route.mock(side_effect=response)

    error = await domain_error()

    assert (error.code, error.http_status) == (code, 502)
    # `pending` не осталось, значит локальные действия снова доступны.
    await assert_closed("failed", code)
    assert recover_calls == []
    assert all(call.method == "GET" for call in keitaro_mock.calls)


@pytest.mark.parametrize(
    ("remote", "flags", "reason"),
    [
        # Множества совпадают с базой: дубль заметен только в сыром ответе.
        ({"offers": [*BASE, BASE[0]]}, (True, False), "has_duplicates"),
        ({"offers": [BASE[0], (18002, "weird", 50)]}, (False, True), "invalid_remote_state"),
        ({"offers": BASE, "schema": "redirect"}, (False, True), "invalid_remote_state"),
        ({"offers": [BASE[0], (18002, "active", 500)]}, (False, True), "invalid_remote_state"),
        ({"offers": [*BASE, (18001, "weird", 50)]}, (True, True), "has_duplicates"),
    ],
    ids=["duplicates", "weird-state", "redirect", "bad-share", "both"],
)
async def test_problem_stream_is_flagged(
    keitaro_mock: KeitaroMock, remote: dict[str, Any], flags: tuple[bool, bool], reason: str
) -> None:
    await seed_added_offer()
    _, before = await load_state()
    mock_get_stream(keitaro_mock, stream_payload(**remote))

    error = await domain_error()

    assert (error.code, error.http_status, error.context) == ("stream_readonly", 409, {"reason": reason})
    await assert_closed("failed", "stream_invalid")
    stream, rows = await load_state()
    assert (stream.has_duplicates, stream.invalid_remote_state) == flags
    assert draft_and_base(rows) == draft_and_base(before)
    assert keitaro_mock.calls == [("GET", "/streams/5000")]


@pytest.mark.parametrize("interruption", [ValueError("bug"), asyncio.CancelledError()], ids=["bug", "cancel"])
async def test_interruption_before_put_fails_attempt(
    monkeypatch: pytest.MonkeyPatch, interruption: BaseException
) -> None:
    await seed_added_offer()

    async def broken_get(self: KeitaroClient, stream_id: int) -> None:
        raise interruption

    monkeypatch.setattr(KeitaroClient, "get_stream", broken_get)

    with pytest.raises(type(interruption)):
        await publisher.push(STREAM_ID, False)

    await assert_closed("failed", "push_interrupted")
    async with campaign_locks.holding(CAMPAIGN_ID):
        pass


# --- Фаза PUT: отказы без применения ---

SENT = [("GET", "/streams/5000"), ("PUT", "/streams/5000")]


def mock_get_base(keitaro_mock: KeitaroMock) -> None:
    mock_get_stream(keitaro_mock, stream_payload(offers=BASE))


async def test_put_connect_error_fails_attempt(
    settings: Settings, clock: ManualClock, recover_calls: list[int]
) -> None:
    await seed_added_offer()
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, json=stream_payload(offers=BASE))
        raise httpx.ConnectError("refused", request=request)

    client = KeitaroClient(
        settings.keitaro_base_url,
        settings.keitaro_api_key.get_secret_value(),
        settings.keitaro_timeout_seconds,
        transport=httpx.MockTransport(handler),
    )
    set_client(client)
    try:
        error = await domain_error()
    finally:
        await client.aclose()

    assert (error.code, error.http_status) == ("keitaro_unavailable", 502)
    await assert_closed("failed", "keitaro_unavailable", put_count=1)
    assert methods == ["GET", "PUT"]
    assert recover_calls == []


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "keitaro_auth_failed"),
        (403, "keitaro_auth_failed"),
        (409, "keitaro_error"),
        # Отказ валидации без ID оффера: подсвечивать нечего.
        (400, "keitaro_error"),
    ],
)
async def test_put_refusal_fails_attempt(
    keitaro_mock: KeitaroMock, recover_calls: list[int], status: int, code: str
) -> None:
    await seed_added_offer()
    _, before = await load_state()
    mock_get_base(keitaro_mock)
    mock_put_stream(keitaro_mock, STREAM_ID, httpx.Response(status, json={"error": "refused"}))

    error = await domain_error()

    assert (error.code, error.http_status) == (code, 502)
    assert error.context["keitaro_status"] == status
    record = await assert_closed("failed", code, put_count=1)
    assert record.error_context is None
    _, rows = await load_state()
    assert draft_and_base(rows) == draft_and_base(before)
    assert keitaro_mock.calls == SENT
    assert recover_calls == []


async def test_put_404_marks_stream_deleted(keitaro_mock: KeitaroMock, recover_calls: list[int]) -> None:
    await seed_added_offer()
    mock_get_base(keitaro_mock)
    mock_put_stream(keitaro_mock, STREAM_ID, httpx.Response(404, json={"error": "Not found"}))

    error = await domain_error()

    assert (error.code, error.context) == ("stream_readonly", {"reason": "deleted_in_keitaro"})
    await assert_closed("failed", "stream_deleted", put_count=1)
    stream, _ = await load_state()
    assert stream.deleted_in_keitaro
    assert recover_calls == []


async def test_put_406_keeps_rejected_offer(keitaro_mock: KeitaroMock, recover_calls: list[int]) -> None:
    await seed_added_offer()
    mock_get_base(keitaro_mock)
    rejection = httpx.Response(406, json={"error": "offer 18003 does not exist"})
    mock_put_stream(keitaro_mock, STREAM_ID, rejection)

    error = await domain_error()

    assert (error.code, error.http_status, error.context) == ("offer_rejected", 409, {"offer_id": 18003})
    record = await assert_closed("failed", "offer_rejected", put_count=1)
    assert record.error_context == {"offer_id": 18003}
    assert recover_calls == []


# --- Неоднозначный PUT и прерывания после отправки ---


async def assert_left_pending(*, put_count: int) -> StreamPush:
    """Попытка не закрыта, но у неё есть `ambiguous_at`: её разберёт восстановление."""
    record = await only_push()
    assert (record.status, record.put_count) == ("pending", put_count)
    assert record.error_code is None and record.finished_at is None
    assert campaign_locks.in_flight_pushes == set()
    assert await operations() == []
    async with database.read_session() as s:
        assert await count_rows(s, StreamEvent) == 0
    async with campaign_locks.holding(CAMPAIGN_ID):
        pass
    return record


@pytest.mark.parametrize(
    "response",
    [
        httpx.ReadTimeout("timeout"),
        httpx.WriteTimeout("timeout"),
        httpx.RemoteProtocolError("closed"),
        httpx.Response(500, json={"error": "boom"}),
        httpx.Response(502, text="bad gateway"),
        httpx.Response(200, text="<html>"),
    ],
    ids=["read-timeout", "write-timeout", "closed", "500", "502", "not-json"],
)
async def test_ambiguous_put_goes_to_recovery(
    keitaro_mock: KeitaroMock,
    recover_calls: list[int],
    clock: ManualClock,
    response: httpx.Response | Exception,
) -> None:
    await seed_added_offer()
    mock_get_base(keitaro_mock)
    mock_put_stream(keitaro_mock, STREAM_ID, response)

    result = await publisher.push(STREAM_ID, False)

    assert result == RECOVERED
    record = await assert_left_pending(put_count=1)
    assert record.ambiguous_at == clock.now
    assert recover_calls == [record.id]
    assert keitaro_mock.calls == SENT


async def test_recovery_runs_under_lock_with_marked_attempt(
    monkeypatch: pytest.MonkeyPatch, keitaro_mock: KeitaroMock, clock: ManualClock
) -> None:
    await seed_added_offer()
    mock_get_base(keitaro_mock)
    mock_put_stream(keitaro_mock, STREAM_ID, httpx.ReadTimeout("timeout"))
    seen: list[tuple[object, ...]] = []

    async def fake_recover(push_id: int) -> PushResult:
        with pytest.raises(LockBusy):
            await campaign_locks.try_acquire(CAMPAIGN_ID)
        record = await only_push()
        seen.append((record.ambiguous_at, push_id in campaign_locks.in_flight_pushes))
        # Восстановление отвечает ошибкой: publisher не должен менять после него состояние.
        clock.advance(60)
        raise errors.push_settling(30)

    monkeypatch.setattr(recovery, "recover", fake_recover)
    sent_at = clock.now

    error = await domain_error()

    assert error.code == "push_settling"
    assert seen == [(sent_at, True)]
    assert (await assert_left_pending(put_count=1)).ambiguous_at == sent_at


async def test_put_is_counted_before_sending(keitaro_mock: KeitaroMock) -> None:
    await seed_added_offer()
    mock_get_base(keitaro_mock)
    seen: list[tuple[str, int]] = []

    async def inspect_then_timeout(request: httpx.Request) -> httpx.Response:
        record = await only_push()
        seen.append((record.status, record.put_count))
        raise httpx.ReadTimeout("timeout", request=request)

    keitaro_mock.put("/streams/5000").mock(side_effect=inspect_then_timeout)

    await publisher.push(STREAM_ID, False)

    assert seen == [("pending", 1)]


@pytest.mark.parametrize("interruption", [ValueError("bug"), asyncio.CancelledError()], ids=["bug", "cancel"])
async def test_interruption_during_put_marks_ambiguous(
    monkeypatch: pytest.MonkeyPatch,
    keitaro_mock: KeitaroMock,
    recover_calls: list[int],
    clock: ManualClock,
    interruption: BaseException,
) -> None:
    await seed_added_offer()
    mock_get_base(keitaro_mock)

    async def broken_put(self: KeitaroClient, stream_id: int, offers: object) -> None:
        raise interruption

    monkeypatch.setattr(KeitaroClient, "replace_stream_offers", broken_put)

    with pytest.raises(type(interruption)):
        await publisher.push(STREAM_ID, False)

    assert (await assert_left_pending(put_count=1)).ambiguous_at == clock.now
    # Запрос оборван вместе с процессом обработки: восстановление запустит следующий вызов.
    assert recover_calls == []
