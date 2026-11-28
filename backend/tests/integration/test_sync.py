"""Синхронизация с Keitaro: применение потоков, Fetch и открытие карточки на настоящей БД."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog
from sqlalchemy import select

from app.config import Settings
from app.db import read_session, write_tx
from app.errors import DomainError, LockBusy
from app.keitaro import provider
from app.keitaro.client import KeitaroClient
from app.keitaro.schemas import KCampaign
from app.locks import campaign_locks
from app.models import Campaign, Stream, StreamEvent, StreamOffer
from app.queries import find_pending, load_bindings, load_campaign, load_stream
from app.services import editor, sync
from app.services.merge import RawStream
from tests.factories import (
    make_binding,
    make_campaign,
    make_offer,
    make_pending_push,
    make_stream,
    make_stream_with_offers,
)
from tests.helpers import ManualClock
from tests.keitaro_mock import (
    KeitaroMock,
    OfferRow,
    binding_id,
    campaign_payload,
    mock_list_streams,
    stream_payload,
)

CAMPAIGN_ID = 1000
STREAM_ID = 5000
A, B, C = 18001, 18002, 18003


@pytest.fixture(autouse=True)
def _environment(db: Path, clock: ManualClock) -> None:
    """Каждому тесту нужны мигрированная БД и управляемые часы."""


@pytest.fixture(autouse=True)
async def _client(settings: Settings, keitaro_mock: KeitaroMock) -> AsyncIterator[None]:
    """Клиент процесса поверх строгого мока: незамоканный вызов Keitaro валит тест."""
    client = KeitaroClient(
        settings.keitaro_base_url,
        settings.keitaro_api_key.get_secret_value(),
        settings.keitaro_timeout_seconds,
    )
    provider.set_client(client)
    try:
        yield
    finally:
        provider.set_client(None)
        await client.aclose()


def raw_stream(
    offers: list[OfferRow] | None = None, id: int = STREAM_ID, schema: str = "landings", **overrides: Any
) -> RawStream:
    payload = stream_payload(id, CAMPAIGN_ID, schema, offers or [], **overrides)
    return RawStream(
        stream_id=payload["id"],
        schema=payload["schema"],
        offers=payload["offers"],
        name=payload["name"],
        position=payload["position"],
        type=payload["type"],
        state=payload["state"],
    )


def redirect_stream(id: int = 4999) -> RawStream:
    return raw_stream(id=id, schema="redirect")


async def apply(*raws: RawStream, created_via_wrapper: bool = False) -> sync.ApplyResult:
    """Применить ответ Keitaro для кампании `CAMPAIGN_ID` отдельной транзакцией."""
    async with write_tx() as s:
        campaign = KCampaign.model_validate(campaign_payload(CAMPAIGN_ID))
        return await sync.apply_remote_streams(
            s, campaign, list(raws), created_via_wrapper=created_via_wrapper
        )


async def seed(*offers: tuple[int, int], **stream_fields: Any) -> None:
    """Белый поток `STREAM_ID` кампании `CAMPAIGN_ID` с офферами `(offer_id, share)`."""
    async with write_tx() as s:
        await make_stream_with_offers(
            s,
            shares=[share for _, share in offers],
            offer_ids=[offer_id for offer_id, _ in offers],
            **stream_fields,
        )


# (status, share, pinned, base_status, base_share, base_pinned)
Layers = tuple[str, int, bool, str, int, bool]


async def layers(stream_id: int = STREAM_ID) -> dict[int, Layers]:
    """Оба слоя привязок потока в порядке `sort_order`."""
    async with read_session() as s:
        return {
            row.offer_id: (
                row.status,
                row.share,
                row.pinned,
                row.base_status,
                row.base_share,
                row.base_pinned,
            )
            for row in await load_bindings(s, stream_id)
        }


def white(share: int, status: str = "active") -> Layers:
    return (status, share, False, status, share, False)


async def get_stream(stream_id: int = STREAM_ID) -> Stream:
    async with read_session() as s:
        stream = await load_stream(s, stream_id)
    assert stream is not None
    return stream


async def get_campaign(campaign_id: int = CAMPAIGN_ID) -> Campaign:
    async with read_session() as s:
        campaign = await load_campaign(s, campaign_id)
    assert campaign is not None
    return campaign


async def events() -> list[StreamEvent]:
    async with read_session() as s:
        return list(await s.scalars(select(StreamEvent).order_by(StreamEvent.id)))


async def dump_rows() -> list[dict[str, Any]]:
    """Все привязки целиком, включая `updated_at` — для проверки «данные не менялись»."""
    async with read_session() as s:
        rows = await s.scalars(select(StreamOffer).order_by(StreamOffer.id))
        return [{c.name: getattr(row, c.name) for c in StreamOffer.__table__.columns} for row in rows]


def codes(result: sync.ApplyResult | sync.FetchResult) -> list[str]:
    return [notice.code for notice in result.notices]


# --- apply_remote_streams ---


async def test_apply_creates_campaign_streams_and_bindings(clock: ManualClock) -> None:
    async with write_tx() as s:
        await make_offer(s, A, name="Detoxin")

    result = await apply(redirect_stream(), raw_stream([(A, "active", 60), (B, "disabled", 40)]))

    assert result.notices == []
    assert result.resend_push_ids == []
    campaign = await get_campaign()
    assert campaign.name == "Campaign 1000"
    assert campaign.url == "https://kt-emulator.test/000003e8"
    assert campaign.synced is True
    assert campaign.fetched_at == clock.now
    assert campaign.listed_at == clock.now
    assert campaign.created_via_wrapper is False
    flow1, flow2 = await get_stream(4999), await get_stream()
    assert (flow1.schema, flow1.position, flow1.invalid_remote_state) == ("redirect", 1, False)
    assert (flow2.schema, flow2.position, flow2.name) == ("landings", 2, "Flow 2")
    assert (flow2.type, flow2.keitaro_state, flow2.fetched_at) == ("regular", "active", clock.now)
    assert await layers(4999) == {}
    assert await layers() == {A: white(60), B: white(40, "disabled")}
    async with read_session() as s:
        first, second = await load_bindings(s, STREAM_ID)
    assert (first.offer_name, first.sort_order, first.keitaro_binding_id) == (
        "Detoxin",
        0,
        binding_id(STREAM_ID, A),
    )
    assert (second.offer_name, second.sort_order) == (f"Оффер {B}", 1)
    # Первый импорт — не «изменение в Keitaro».
    assert await events() == []


async def test_apply_marks_campaign_created_via_wrapper_and_keeps_the_flag() -> None:
    await apply(raw_stream([(A, "active", 100)]), created_via_wrapper=True)
    assert (await get_campaign()).created_via_wrapper is True

    await apply(raw_stream([(A, "active", 100)]))

    assert (await get_campaign()).created_via_wrapper is True


async def test_apply_accepts_existing_local_campaign(clock: ManualClock) -> None:
    async with write_tx() as s:
        await make_campaign(s, synced=False, name="Локальная", geo=["CL"])
    stale = await get_campaign()
    clock.advance(60)

    async with write_tx() as s:
        await sync.apply_remote_streams(s, stale, [raw_stream([(A, "active", 100)])])

    campaign = await get_campaign()
    assert (campaign.name, campaign.geo, campaign.synced) == ("Локальная", ["CL"], True)
    assert campaign.fetched_at == clock.now
    assert await layers() == {A: white(100)}


async def test_apply_keeps_campaign_fields_missing_from_response() -> None:
    async with write_tx() as s:
        await make_campaign(s)

    async with write_tx() as s:
        remote = KCampaign(id=CAMPAIGN_ID, name="Новое имя", alias="newalias")
        await sync.apply_remote_streams(s, remote, [])

    campaign = await get_campaign()
    assert (campaign.name, campaign.domain_id, campaign.state) == ("Новое имя", 1813, "active")
    assert campaign.url == "https://kt-emulator.test/newalias"


async def test_apply_writes_one_external_change_event_with_base_shares() -> None:
    await seed((A, 50), (B, 50))

    with structlog.contextvars.bound_contextvars(request_id="req-1"):
        await apply(raw_stream([(B, "active", 100)]))

    [event] = await events()
    assert (event.kind, event.scope, event.stream_id, event.request_id) == (
        "external_change",
        "published",
        STREAM_ID,
        "req-1",
    )
    assert event.shares_before == {str(A): 50, str(B): 50}
    assert event.shares_after == {str(A): 0, str(B): 100}
    assert event.details is not None
    assert [change["offer_id"] for change in event.details["changes"]] == [A, B]


async def test_apply_event_without_share_changes_has_no_shares() -> None:
    await seed((A, 50), (B, 50))

    await apply(raw_stream([(A, "disabled", 50), (B, "active", 50)]))

    [event] = await events()
    assert (event.shares_before, event.shares_after) == (None, None)


async def test_apply_recompute_notice_includes_share_warnings() -> None:
    async with write_tx() as s:
        await make_stream(s)
        # Локальный pin ещё не опубликован — это намерение пользователя, поэтому доли пересчитываются.
        await make_binding(s, STREAM_ID, A, share=100, pinned=True)

    result = await apply(raw_stream([(A, "active", 100), (B, "active", 30)]))

    assert codes(result) == ["shares_recomputed", "all_pinned_new_zero"]
    assert await layers() == {
        A: ("active", 100, True, "active", 100, False),
        B: ("active", 0, False, "active", 30, False),
    }
    # Те же данные ещё раз: доли не меняются — уведомлять не о чем.
    assert codes(await apply(raw_stream([(A, "active", 100), (B, "active", 30)]))) == []


async def test_apply_marks_missing_stream_deleted_and_revives_it() -> None:
    await seed((A, 100))

    result = await apply(redirect_stream())

    assert codes(result) == ["stream_deleted"]
    assert (await get_stream()).deleted_in_keitaro is True
    assert await layers() == {A: white(100)}
    assert codes(await apply(redirect_stream())) == []

    await apply(redirect_stream(), raw_stream([(A, "active", 100)]))

    assert (await get_stream()).deleted_in_keitaro is False


@pytest.mark.parametrize(
    ("offers", "schema", "duplicates", "invalid"),
    [
        ([(A, "active", 50), (A, "active", 50)], "landings", True, False),
        ([(A, "weird", 100)], "landings", False, True),
        ([(A, "active", 150)], "landings", False, True),
        ([(A, "active", 50), (A, "weird", 50)], "landings", True, True),
        ([], "redirect", False, True),
    ],
    ids=["duplicates", "invalid_state", "invalid_share", "both", "not_landings"],
)
async def test_apply_problem_stream_is_flagged_and_not_merged(
    offers: list[OfferRow], schema: str, duplicates: bool, invalid: bool
) -> None:
    async with write_tx() as s:
        await make_stream(s, normalize_pending=True)
        await make_binding(s, STREAM_ID, A, status="removed", base_share=50)
        await make_binding(s, STREAM_ID, B, share=100, pinned=True, base_share=50)
    before = await dump_rows()

    result = await apply(raw_stream(offers, schema=schema))

    stream = await get_stream()
    assert (stream.has_duplicates, stream.invalid_remote_state) == (duplicates, invalid)
    assert (stream.schema, stream.normalize_pending) == (schema, True)
    assert codes(result) == ["stream_invalid"]
    assert await dump_rows() == before
    assert await events() == []


@pytest.mark.parametrize("missing", ["id", "offer_id", "share"])
async def test_apply_row_with_missing_field_is_invalid_state(missing: str) -> None:
    await seed((A, 100))
    raw = raw_stream([(A, "active", 100)])
    del raw.offers[0][missing]

    await apply(raw)

    assert (await get_stream()).invalid_remote_state is True
    assert await layers() == {A: white(100)}


async def test_apply_empty_offer_stream_that_changed_schema_stays_flagged() -> None:
    await apply(raw_stream([]))

    await apply(raw_stream(schema="redirect"))
    await apply(raw_stream(schema="redirect"))

    assert (await get_stream()).invalid_remote_state is True

    await apply(raw_stream([]))

    assert (await get_stream()).invalid_remote_state is False


async def test_apply_new_problem_stream_has_no_bindings_until_correct_response() -> None:
    await apply(raw_stream([(A, "active", 50), (A, "active", 50)]))
    assert await layers() == {}
    assert (await get_stream()).has_duplicates is True

    await apply(raw_stream([(A, "active", 100)]))

    assert await layers() == {A: white(100)}
    assert (await get_stream()).has_duplicates is False


async def test_apply_pending_stream_is_not_merged() -> None:
    await seed((A, 50), (B, 50))
    async with write_tx() as s:
        await make_pending_push(s, STREAM_ID)
    before = await dump_rows()

    result = await apply(
        raw_stream([(B, "active", 100)], name="Переименован"), raw_stream([(C, "active", 100)], id=5001)
    )

    assert codes(result) == ["push_checking"]
    assert result.resend_push_ids == []
    assert (await get_stream()).name == "Переименован"
    assert [row for row in await dump_rows() if row["stream_id"] == STREAM_ID] == before
    assert await layers(5001) == {C: white(100)}
    assert await events() == []


async def test_apply_missing_pending_stream_keeps_push() -> None:
    await seed((A, 100))
    async with write_tx() as s:
        await make_pending_push(s, STREAM_ID)

    result = await apply()

    assert codes(result) == ["stream_deleted", "push_checking"]
    async with read_session() as s:
        assert await find_pending(s, STREAM_ID) is not None


# --- fetch ---

STREAMS_PATH = f"/campaigns/{CAMPAIGN_ID}/streams"
CAMPAIGN_PATH = f"/campaigns/{CAMPAIGN_ID}"


def keitaro_returns(mock: KeitaroMock, offers: list[OfferRow], **overrides: Any) -> None:
    """Следующий `list_streams` вернёт один офферный поток с этими офферами."""
    mock_list_streams(mock, CAMPAIGN_ID, [stream_payload(STREAM_ID, CAMPAIGN_ID, offers=offers, **overrides)])


async def fetch_with(mock: KeitaroMock, offers: list[OfferRow]) -> sync.FetchResult:
    keitaro_returns(mock, offers)
    return await sync.fetch(CAMPAIGN_ID)


async def test_fetch_unknown_campaign_imports_it(keitaro_mock: KeitaroMock) -> None:
    keitaro_mock.get(CAMPAIGN_PATH).respond(200, json=campaign_payload(CAMPAIGN_ID, name="Из Keitaro"))
    mock_list_streams(
        keitaro_mock,
        CAMPAIGN_ID,
        [
            stream_payload(4999, CAMPAIGN_ID, "redirect"),
            stream_payload(STREAM_ID, CAMPAIGN_ID, offers=[(A, "active", 100)]),
        ],
    )

    result = await sync.fetch(CAMPAIGN_ID)

    assert result.notices == []
    assert keitaro_mock.calls == [("GET", CAMPAIGN_PATH), ("GET", STREAMS_PATH)]
    campaign = await get_campaign()
    assert (campaign.name, campaign.synced, campaign.created_via_wrapper) == ("Из Keitaro", True, False)
    assert (await get_stream(4999)).schema == "redirect"
    assert await layers() == {A: white(100)}


async def test_fetch_known_campaign_does_not_request_it(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_campaign(s, synced=False)

    await fetch_with(keitaro_mock, [(A, "active", 100)])

    assert keitaro_mock.calls == [("GET", STREAMS_PATH)]
    assert (await get_campaign()).synced is True


# Строки таблицы переходов features.md: локальная строка A, A в Keitaro, A и B после Fetch.
# Рядом всегда есть нетронутый B с долей 50, он же остаётся в Keitaro без изменений.
Transition = tuple[dict[str, Any], tuple[str, int] | None, Layers, Layers]
_PINNED = {"share": 50, "pinned": True, "base_pinned": True}
_LOCALLY_REMOVED = {"status": "removed", "base_share": 50}
_ARCHIVED = {"status": "removed", "base_status": "removed"}
_DISABLED = {"status": "disabled", "share": 50, "base_status": "disabled"}

TRANSITIONS: dict[str, Transition] = {
    "pulled_share": ({"share": 50}, ("active", 70), white(70), white(50)),
    "deleted_in_keitaro": (_PINNED, None, white(0, "removed"), white(50)),
    "removed_both": (_LOCALLY_REMOVED, None, white(0, "removed"), white(50)),
    "local_remove_kept": (
        _LOCALLY_REMOVED,
        ("active", 50),
        ("removed", 0, False, "active", 50, False),
        ("active", 100, False, "active", 50, False),
    ),
    "returned_in_keitaro": (_ARCHIVED, ("active", 50), white(50), white(50)),
    "bring_back_matched": ({"share": 50, "base_status": "removed"}, ("active", 50), white(50), white(50)),
    "bring_back_waits_push": (
        {"share": 50, "base_status": "removed"},
        None,
        ("active", 50, False, "removed", 0, False),
        white(50),
    ),
    "add_waits_push": (
        {"share": 50, "base_status": "none"},
        None,
        ("active", 50, False, "none", 0, False),
        white(50),
    ),
    "added_both": ({"share": 50, "base_status": "none"}, ("active", 40), white(40), white(50)),
    "disabled_in_keitaro": (_PINNED, ("disabled", 30), white(30, "disabled"), white(50)),
    "disabled_overrides_local_remove": (
        _LOCALLY_REMOVED,
        ("disabled", 50),
        white(50, "disabled"),
        white(50),
    ),
    "enabled_again": (_DISABLED, ("active", 50), white(50), white(50)),
    "disabled_deleted": (_DISABLED, None, white(0, "removed"), white(50)),
}


@pytest.mark.parametrize(("local", "remote", "after_a", "after_b"), TRANSITIONS.values(), ids=TRANSITIONS)
async def test_fetch_transition(
    keitaro_mock: KeitaroMock,
    local: dict[str, Any],
    remote: tuple[str, int] | None,
    after_a: Layers,
    after_b: Layers,
) -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, A, **local)
        await make_binding(s, STREAM_ID, B, share=50)
    remote_a: list[OfferRow] = [] if remote is None else [(A, *remote)]

    await fetch_with(keitaro_mock, [*remote_a, (B, "active", 50)])

    assert await layers() == {A: after_a, B: after_b}


async def test_fetch_appends_new_offer_to_the_end(keitaro_mock: KeitaroMock) -> None:
    await seed((B, 50), (C, 50))

    await fetch_with(keitaro_mock, [(A, "active", 20), (C, "active", 40), (B, "active", 40)])

    assert list((await layers()).items()) == [(B, white(40)), (C, white(40)), (A, white(20))]


async def test_fetch_removed_in_keitaro_never_returns_with_local_add(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, A, share=34, base_share=50)
        await make_binding(s, STREAM_ID, B, share=33, base_share=50)
        await make_binding(s, STREAM_ID, C, share=33, base_status="none")

    result = await fetch_with(keitaro_mock, [(B, "active", 100)])

    assert await layers() == {
        A: ("removed", 0, False, "removed", 0, False),
        B: ("active", 50, False, "active", 100, False),
        C: ("active", 50, False, "none", 0, False),
    }
    assert codes(result) == ["shares_recomputed"]
    [event] = await events()
    assert event.shares_before == {str(A): 50, str(B): 50}
    assert event.shares_after == {str(A): 0, str(B): 100}


async def test_fetch_local_and_remote_additions_recompute(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, A, share=34, base_share=50)
        await make_binding(s, STREAM_ID, B, share=33, base_share=50)
        await make_binding(s, STREAM_ID, C, share=33, base_status="none")
    d = 18004
    result = await fetch_with(keitaro_mock, [(A, "active", 34), (B, "active", 33), (d, "active", 33)])
    assert [row[1] for row in (await layers()).values()] == [25, 25, 25, 25]
    assert "shares_recomputed" in codes(result)


async def test_fetch_pin_difference_alone_recomputes(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, A, share=30, base_share=50, pinned=True)
        await make_binding(s, STREAM_ID, B, share=50, base_share=50)
    result = await fetch_with(keitaro_mock, [(A, "active", 50), (B, "active", 50)])
    assert (await layers())[A][:3] == ("active", 30, True)
    assert (await layers())[B][1] == 70
    assert "shares_recomputed" in codes(result)


async def test_fetch_deleted_pinned_offer_cancel_and_bring_back(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_offer(s, A)
        await make_binding(s, STREAM_ID, A, share=25, base_share=25, pinned=True, base_pinned=True)
        await make_binding(s, STREAM_ID, B, share=75, base_share=75)
        await make_binding(s, STREAM_ID, C, share=0, base_status="none")
    await fetch_with(keitaro_mock, [(B, "active", 100)])
    assert (await layers())[A] == white(0, "removed")
    await editor.cancel(STREAM_ID)
    assert await layers() == {A: white(0, "removed"), B: white(100)}
    await editor.restore_offer(STREAM_ID, A)
    restored = (await layers())[A]
    assert restored[0] == "active" and not restored[2] and not restored[5]


async def test_fetch_matching_add_takes_keitaro_shares(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, A, share=34, base_share=50)
        await make_binding(s, STREAM_ID, B, share=33, base_share=50)
        await make_binding(s, STREAM_ID, C, share=33, base_status="none")

    result = await fetch_with(keitaro_mock, [(A, "active", 60), (B, "active", 30), (C, "active", 10)])

    assert await layers() == {A: white(60), B: white(30), C: white(10)}
    assert result.notices == []
    async with read_session() as s:
        bindings = await load_bindings(s, STREAM_ID)
    assert bindings[2].keitaro_binding_id == binding_id(STREAM_ID, C)


async def test_fetch_keeps_normalized_shares(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_stream(s, normalize_pending=True)
        await make_binding(s, STREAM_ID, A, share=50, base_share=50)
        await make_binding(s, STREAM_ID, B, share=50, base_share=40)

    result = await fetch_with(keitaro_mock, [(A, "active", 50), (B, "active", 40)])

    assert await layers() == {A: white(50), B: ("active", 50, False, "active", 40, False)}
    assert (await get_stream()).normalize_pending is True
    assert result.notices == []
    assert await events() == []

    # Доли в Keitaro изменились: черновик снова выравнивается поверх новой базы.
    await fetch_with(keitaro_mock, [(A, "active", 70), (B, "active", 40)])

    assert await layers() == {
        A: ("active", 50, False, "active", 70, False),
        B: ("active", 50, False, "active", 40, False),
    }


async def test_fetch_recomputes_shares_of_stream_with_normalize_flag(keitaro_mock: KeitaroMock) -> None:
    # Черновик ещё равен базе 50/40: пересчитать доли должен сам Fetch.
    await seed((A, 50), (B, 40), normalize_pending=True)

    result = await fetch_with(keitaro_mock, [(A, "active", 50), (B, "active", 40)])

    assert await layers() == {
        A: ("active", 50, False, "active", 50, False),
        B: ("active", 50, False, "active", 40, False),
    }
    assert codes(result) == ["shares_recomputed"]


@pytest.mark.parametrize("local_add", [False, True], ids=["white", "with_local_add"])
async def test_repeated_fetch_changes_nothing(
    keitaro_mock: KeitaroMock, clock: ManualClock, local_add: bool
) -> None:
    await seed((A, 50), (B, 50))
    if local_add:
        async with write_tx() as s:
            await make_binding(s, STREAM_ID, C, share=0, base_status="none")
    await fetch_with(keitaro_mock, [(A, "active", 100)])
    rows, history = await dump_rows(), len(await events())
    clock.advance(60)

    result = await fetch_with(keitaro_mock, [(A, "active", 100)])

    assert result.notices == []
    assert await dump_rows() == rows
    assert len(await events()) == history == 1


async def test_fetch_missing_stream_is_marked_deleted(keitaro_mock: KeitaroMock) -> None:
    await seed((A, 100))
    mock_list_streams(keitaro_mock, CAMPAIGN_ID, [])

    result = await sync.fetch(CAMPAIGN_ID)

    assert codes(result) == ["stream_deleted"]
    assert (await get_stream()).deleted_in_keitaro is True
    assert await layers() == {A: white(100)}


async def test_fetch_deleted_campaign_is_marked(keitaro_mock: KeitaroMock) -> None:
    await seed((A, 100))
    before = await dump_rows()
    keitaro_mock.get(STREAMS_PATH).respond(404, json={"error": "Campaign not found"})

    result = await sync.fetch(CAMPAIGN_ID)

    assert codes(result) == ["campaign_deleted"]
    assert (await get_campaign()).deleted_in_keitaro is True
    assert await dump_rows() == before
    assert await events() == []


async def test_fetch_restored_campaign_loses_deleted_mark(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_campaign(s, deleted_in_keitaro=True)

    await fetch_with(keitaro_mock, [(A, "active", 100)])

    assert (await get_campaign()).deleted_in_keitaro is False


@pytest.mark.parametrize("missing", ["campaign", "streams"])
async def test_fetch_unknown_missing_campaign_is_404(keitaro_mock: KeitaroMock, missing: str) -> None:
    not_found = httpx.Response(404, json={"error": "Campaign not found"})
    found = httpx.Response(200, json=campaign_payload(CAMPAIGN_ID))
    keitaro_mock.get(CAMPAIGN_PATH).mock(return_value=not_found if missing == "campaign" else found)
    keitaro_mock.get(STREAMS_PATH).mock(return_value=not_found)

    with pytest.raises(DomainError) as caught:
        await sync.fetch(CAMPAIGN_ID)

    assert (caught.value.code, caught.value.http_status) == ("campaign_not_found", 404)
    async with read_session() as s:
        assert await load_campaign(s, CAMPAIGN_ID) is None


async def test_fetch_problem_responses_keep_local_layers_until_correct_one(
    keitaro_mock: KeitaroMock,
) -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, A, status="removed", base_share=50)
        await make_binding(s, STREAM_ID, B, share=100, pinned=True, base_share=50)
    before = await dump_rows()

    await fetch_with(keitaro_mock, [(B, "active", 50), (B, "active", 50)])

    assert (await get_stream()).has_duplicates is True
    assert await dump_rows() == before

    await fetch_with(keitaro_mock, [(A, "weird", 50), (B, "active", 50)])

    stream = await get_stream()
    assert (stream.has_duplicates, stream.invalid_remote_state) == (False, True)
    assert await dump_rows() == before
    assert await events() == []

    await fetch_with(keitaro_mock, [(A, "active", 40), (B, "active", 60)])

    stream = await get_stream()
    assert (stream.has_duplicates, stream.invalid_remote_state) == (False, False)
    assert await layers() == {
        A: ("removed", 0, False, "active", 40, False),
        B: ("active", 100, True, "active", 60, False),
    }
    assert [event.kind for event in await events()] == ["external_change"]


async def test_fetch_invalid_row_does_not_block_other_stream(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_stream(s)
        await make_binding(s, STREAM_ID, A, status="removed", base_share=50)
        await make_binding(s, STREAM_ID, B, share=100, pinned=True, base_share=50)
        await make_stream(s, id=5001, position=3)
        await make_binding(s, 5001, C, share=100)
    before = await layers()
    broken = stream_payload(STREAM_ID, CAMPAIGN_ID)
    broken["offers"] = [None]
    mock_list_streams(
        keitaro_mock,
        CAMPAIGN_ID,
        [broken, stream_payload(5001, CAMPAIGN_ID, offers=[(C, "active", 80)])],
    )

    result = await sync.fetch(CAMPAIGN_ID)

    assert codes(result) == ["stream_invalid"]
    assert (await get_stream()).invalid_remote_state is True
    assert await layers() == before
    assert await layers(5001) == {C: white(80)}
    assert [event.stream_id for event in await events()] == [5001]


async def test_fetch_skips_pending_stream_and_merges_others(keitaro_mock: KeitaroMock) -> None:
    await seed((A, 100))
    async with write_tx() as s:
        await make_pending_push(s, STREAM_ID)
    before = await dump_rows()
    mock_list_streams(
        keitaro_mock,
        CAMPAIGN_ID,
        [
            stream_payload(STREAM_ID, CAMPAIGN_ID, offers=[(B, "active", 100)]),
            stream_payload(5001, CAMPAIGN_ID, offers=[(C, "active", 100)]),
        ],
    )

    result = await sync.fetch(CAMPAIGN_ID)

    assert codes(result) == ["push_checking"]
    assert [row for row in await dump_rows() if row["stream_id"] == STREAM_ID] == before
    assert await layers(5001) == {C: white(100)}
    async with read_session() as s:
        assert await find_pending(s, STREAM_ID) is not None


async def test_fetch_busy_lock(keitaro_mock: KeitaroMock) -> None:
    async with campaign_locks.holding(CAMPAIGN_ID):
        with pytest.raises(LockBusy):
            await sync.fetch(CAMPAIGN_ID)
    assert keitaro_mock.calls == []


async def test_fetch_holds_lock_during_http_and_releases_it(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_campaign(s)

    async def respond(_request: httpx.Request) -> httpx.Response:
        with pytest.raises(LockBusy):
            await campaign_locks.try_acquire(CAMPAIGN_ID)
        return httpx.Response(200, json=[])

    keitaro_mock.get(STREAMS_PATH).mock(side_effect=respond)

    await sync.fetch(CAMPAIGN_ID)

    async with campaign_locks.holding(CAMPAIGN_ID):
        pass


FAILURES: dict[str, tuple[httpx.Response | Exception, str]] = {
    "server_error": (httpx.Response(500, json={"error": "boom"}), "keitaro_error"),
    "auth": (httpx.Response(401, json={"error": "Unauthorized"}), "keitaro_auth_failed"),
    "network": (httpx.ConnectError("нет сети"), "keitaro_unavailable"),
    "timeout": (httpx.ReadTimeout("долго"), "keitaro_unavailable"),
    "bad_body": (httpx.Response(200, json={"streams": []}), "keitaro_error"),
}


@pytest.mark.parametrize("known", [True, False], ids=["known", "unknown"])
@pytest.mark.parametrize(("failure", "code"), FAILURES.values(), ids=FAILURES)
async def test_fetch_failure_keeps_data(
    keitaro_mock: KeitaroMock, failure: httpx.Response | Exception, code: str, known: bool
) -> None:
    if known:
        await seed((A, 100))
        await apply(raw_stream([(A, "active", 80)]))
        async with write_tx() as s:
            campaign = await load_campaign(s, CAMPAIGN_ID)
            assert campaign is not None
            campaign.synced = False
    else:
        keitaro_mock.get(CAMPAIGN_PATH).respond(200, json=campaign_payload(CAMPAIGN_ID))
    before = await dump_rows()
    campaign_before = await get_campaign() if known else None
    stream_before = await get_stream() if known else None
    history_before = [
        {c.name: getattr(event, c.name) for c in StreamEvent.__table__.columns} for event in await events()
    ]
    route = keitaro_mock.get(STREAMS_PATH)
    if isinstance(failure, Exception):
        route.mock(side_effect=failure)
    else:
        route.mock(return_value=failure)

    with pytest.raises(DomainError) as caught:
        await sync.fetch(CAMPAIGN_ID)

    assert (caught.value.code, caught.value.http_status) == (code, 502)
    assert caught.value.context["campaign_id"] == CAMPAIGN_ID
    assert await dump_rows() == before
    async with read_session() as s:
        campaign = await load_campaign(s, CAMPAIGN_ID)
    assert (campaign is not None) == known
    if campaign is not None:
        assert campaign_before is not None and stream_before is not None
        assert (campaign.synced, campaign.fetched_at, campaign.deleted_in_keitaro) == (
            campaign_before.synced,
            campaign_before.fetched_at,
            campaign_before.deleted_in_keitaro,
        )
        stream = await get_stream()
        assert {c.name: getattr(stream, c.name) for c in Stream.__table__.columns} == {
            c.name: getattr(stream_before, c.name) for c in Stream.__table__.columns
        }
    assert [
        {c.name: getattr(event, c.name) for c in StreamEvent.__table__.columns} for event in await events()
    ] == history_before
    async with campaign_locks.holding(CAMPAIGN_ID):
        pass


async def test_fetch_does_http_outside_transaction_and_reads_fresh_draft(
    keitaro_mock: KeitaroMock,
) -> None:
    await seed((A, 100))
    async with write_tx() as s:
        await make_stream(s, id=5001, position=3)

    async def respond(_request: httpx.Request) -> httpx.Response:
        # Пока Keitaro «отвечает», идут локальные правки: открытая транзакция записи Fetch их не пустила бы.
        async with asyncio.timeout(2):
            async with write_tx() as s:
                await make_binding(s, 5001, C, base_status="none")
                await make_binding(s, STREAM_ID, B, share=0, base_status="none")
        streams = [
            stream_payload(STREAM_ID, CAMPAIGN_ID, offers=[(A, "active", 100)]),
            stream_payload(5001, CAMPAIGN_ID),
        ]
        return httpx.Response(200, json=streams)

    keitaro_mock.get(STREAMS_PATH).mock(side_effect=respond)

    await sync.fetch(CAMPAIGN_ID)

    # Правка, сделанная во время HTTP, учтена слиянием: добавление ждёт Push, доли пересчитаны.
    assert await layers() == {
        A: ("active", 50, False, "active", 100, False),
        B: ("active", 50, False, "none", 0, False),
    }
    assert list(await layers(5001)) == [C]


# --- open_campaign ---


async def test_open_unknown_campaign_fetches_once(keitaro_mock: KeitaroMock) -> None:
    keitaro_mock.get(CAMPAIGN_PATH).respond(200, json=campaign_payload(CAMPAIGN_ID))
    keitaro_returns(keitaro_mock, [(A, "active", 100)])

    await sync.open_campaign(CAMPAIGN_ID)
    await sync.open_campaign(CAMPAIGN_ID)

    assert keitaro_mock.calls == [("GET", CAMPAIGN_PATH), ("GET", STREAMS_PATH)]
    assert (await get_campaign()).synced is True
    assert await layers() == {A: white(100)}


async def test_open_unsynced_campaign_fetches(keitaro_mock: KeitaroMock) -> None:
    async with write_tx() as s:
        await make_campaign(s, synced=False)
    keitaro_returns(keitaro_mock, [(A, "active", 100)])

    await sync.open_campaign(CAMPAIGN_ID)

    assert keitaro_mock.calls == [("GET", STREAMS_PATH)]
    assert (await get_campaign()).synced is True


async def test_open_synced_campaign_does_not_call_keitaro(keitaro_mock: KeitaroMock) -> None:
    await seed((A, 100))

    async with campaign_locks.holding(CAMPAIGN_ID):
        # Синхронизированной кампании блокировка не нужна: карточка открывается и во время Push.
        await sync.open_campaign(CAMPAIGN_ID)

    assert keitaro_mock.calls == []


async def test_open_unsynced_campaign_busy_lock() -> None:
    async with campaign_locks.holding(CAMPAIGN_ID):
        with pytest.raises(LockBusy):
            await sync.open_campaign(CAMPAIGN_ID)
