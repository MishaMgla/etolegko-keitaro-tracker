"""`services.views`: `CampaignView` и `StreamView` для любых состояний данных."""

import pytest

from app.api.schemas import OfferRowChanged, StreamView
from app.db import read_session, write_tx
from app.errors import DomainError
from app.services import views
from tests.factories import (
    make_binding,
    make_offer,
    make_stream,
    make_stream_with_offers,
)

STREAM_ID = 5000

pytestmark = pytest.mark.usefixtures("db")


async def _view(stream_id: int = STREAM_ID) -> StreamView:
    async with read_session() as s:
        return await views.stream_view(s, stream_id)


# --- Строки офферов ---


async def test_non_offer_stream_has_no_offers() -> None:
    async with write_tx() as s:
        await make_stream(s, schema="redirect", position=1)
        # Привязки бывшего офферного потока в карточку не попадают.
        await make_binding(s, STREAM_ID, 18001)

    view = await _view()

    assert view.is_offer_stream is False
    assert view.offers == []
    assert (view.id, view.name, view.position, view.schema_) == (STREAM_ID, "Flow 1", 1, "redirect")


async def test_freshly_imported_empty_landings_stream_is_offer_stream() -> None:
    async with write_tx() as s:
        await make_stream(s)

    view = await _view()

    assert view.is_offer_stream is True
    assert view.offers == []


async def test_schema_field_is_serialized_as_schema() -> None:
    async with write_tx() as s:
        await make_stream(s)

    assert (await _view()).model_dump()["schema"] == "landings"


async def test_offer_rows_follow_sort_order_and_carry_both_layers() -> None:
    async with write_tx() as s:
        await make_offer(s, 18002, countries=("CL", "PE"))
        await make_stream(s)
        await make_binding(s, STREAM_ID, 18001, sort_order=2, share=40, base_share=50, pinned=True)
        await make_binding(s, STREAM_ID, 18002, sort_order=0, share=60, base_share=50)
        await make_binding(s, STREAM_ID, 18003, sort_order=1, status="removed", base_share=30)

    rows = (await _view()).offers

    assert [row.offer_id for row in rows] == [18002, 18003, 18001]
    first, removed, last = rows
    assert (first.name, first.countries) == ("18002 Offer", ["CL", "PE"])
    assert (removed.status, removed.share) == ("removed", 0)
    assert (removed.base_status, removed.base_share) == ("active", 30)
    assert removed.changed == OfferRowChanged(membership=True, pin=False, share=True)
    assert (last.pinned, last.base_pinned) == (True, False)
    assert last.changed == OfferRowChanged(membership=False, pin=True, share=True)


async def test_offer_missing_from_catalog_keeps_name_snapshot() -> None:
    async with write_tx() as s:
        await make_offer(s, 18001, name="Каталожное имя")
        await make_stream(s)
        await make_binding(s, STREAM_ID, 18001, share=50, offer_name="Имя при добавлении")
        await make_binding(s, STREAM_ID, 18002, share=50, offer_name="Пропавший оффер")

    known, missing = (await _view()).offers

    assert (known.in_catalog, known.name, known.countries) == (True, "Имя при добавлении", ["CL"])
    assert (missing.in_catalog, missing.name, missing.countries) == (False, "Пропавший оффер", [])


async def test_other_streams_bindings_are_not_mixed_in() -> None:
    async with write_tx() as s:
        await make_stream_with_offers(s, shares=(100,))
        await make_stream_with_offers(s, shares=(100,), offer_ids=(18009,), id=5001)

    assert [row.offer_id for row in (await _view(5001)).offers] == [18009]


async def test_unknown_stream_is_not_found() -> None:
    with pytest.raises(DomainError) as caught:
        await _view(404)

    assert (caught.value.code, caught.value.http_status) == ("stream_not_found", 404)
