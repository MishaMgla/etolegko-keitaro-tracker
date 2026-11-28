"""Синхронизация с Keitaro: применение потоков, Fetch и открытие карточки на настоящей БД."""

from pathlib import Path
from typing import Any

import pytest
import structlog
from sqlalchemy import select

from app.db import read_session, write_tx
from app.keitaro.schemas import KCampaign
from app.models import Campaign, Stream, StreamEvent, StreamOffer
from app.queries import find_pending, load_bindings, load_campaign, load_stream
from app.services import sync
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
from tests.keitaro_mock import OfferRow, binding_id, campaign_payload, stream_payload

CAMPAIGN_ID = 1000
STREAM_ID = 5000
A, B, C = 18001, 18002, 18003


@pytest.fixture(autouse=True)
def _environment(db: Path, clock: ManualClock) -> None:
    """Каждому тесту нужны мигрированная БД и управляемые часы."""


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
