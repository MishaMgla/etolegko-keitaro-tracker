from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.services.merge import RawStream
from app.services.push_decision import check_raw, decide_before_put, decide_recovery
from app.services.snapshot import OfferTriple, Snapshot

AMBIGUOUS_AT = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)
SETTLE = 30

BASE: list[OfferTriple] = [(1, "active", 50), (2, "active", 50)]
TARGET: list[OfferTriple] = [(1, "active", 34), (2, "active", 33), (3, "active", 33)]
OTHER: list[OfferTriple] = [(1, "active", 100)]


def offer(offer_id: int, state: str = "active", share: int = 100) -> dict[str, Any]:
    return {"id": 900 + offer_id, "offer_id": offer_id, "state": state, "share": share}


def raw(offers: list[dict[str, Any]], schema: str = "landings") -> RawStream:
    return RawStream(stream_id=5000, schema=schema, offers=offers)


def keitaro(triples: list[OfferTriple]) -> list[dict[str, Any]]:
    """Ответ Keitaro с теми же офферами: другой порядок и технические поля."""
    return [offer(offer_id, state, share) for offer_id, state, share in reversed(triples)]


def snap(offers: list[OfferTriple], pin_only: bool = False) -> Snapshot:
    return Snapshot(offers=tuple(offers), removed=frozenset(), pins={}, pin_only=pin_only)


# --- check_raw ---


@pytest.mark.parametrize(
    "offers",
    [
        pytest.param([], id="empty"),
        pytest.param([offer(1, share=60), offer(2, share=40)], id="active"),
        pytest.param([offer(1), offer(2, "disabled", 40)], id="with-disabled"),
        pytest.param([offer(1, share=50), offer(2, share=40)], id="sum-is-not-checked"),
    ],
)
def test_check_raw_clean_response(offers: list[dict[str, Any]]) -> None:
    assert check_raw(raw(offers)) == []


@pytest.mark.parametrize(
    "offers",
    [
        # `as_set` схлопнул бы полные повторы в одну тройку и совпал бы с базой.
        pytest.param([offer(1), offer(1)], id="identical"),
        pytest.param([offer(1, share=60), offer(1, share=40)], id="different-share"),
        pytest.param([offer(1), offer(1, "disabled", 0)], id="different-state"),
    ],
)
def test_check_raw_duplicates(offers: list[dict[str, Any]]) -> None:
    assert check_raw(raw(offers)) == ["duplicates"]


@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(offer(1, "weird"), id="unknown"),
        pytest.param(offer(1, ""), id="empty"),
        pytest.param({"offer_id": 1, "share": 100}, id="missing"),
        pytest.param({"offer_id": 1, "share": 100, "state": None}, id="null"),
        pytest.param({"offer_id": 1, "share": 100, "state": ["active"]}, id="not-a-string"),
    ],
)
def test_check_raw_invalid_state(broken: dict[str, Any]) -> None:
    assert check_raw(raw([broken, offer(2, share=0)])) == ["invalid_state"]


@pytest.mark.parametrize("schema", ["redirect", "action", ""])
def test_check_raw_not_landings(schema: str) -> None:
    assert check_raw(raw([], schema=schema)) == ["not_landings"]


def test_check_raw_reports_each_problem_once() -> None:
    offers = [offer(1, "weird"), offer(1, "weird"), offer(1, "other")]

    assert check_raw(raw(offers, schema="redirect")) == ["duplicates", "invalid_state", "not_landings"]


# --- decide_before_put ---


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        pytest.param(BASE, "proceed", id="base"),
        pytest.param(TARGET, "already_applied", id="snapshot"),
        pytest.param(OTHER, "conflict", id="membership"),
        pytest.param([(1, "active", 60), (2, "active", 40)], "conflict", id="share"),
        pytest.param([(1, "active", 50), (2, "disabled", 50)], "conflict", id="state"),
        pytest.param([], "conflict", id="emptied"),
    ],
)
def test_decide_before_put(remote: list[OfferTriple], expected: str) -> None:
    assert decide_before_put(keitaro(remote), BASE, snap(TARGET)) == expected


def test_decide_before_put_pin_only_proceeds() -> None:
    assert decide_before_put(keitaro(BASE), BASE, snap(BASE, pin_only=True)) == "proceed"


def test_decide_before_put_empty_snapshot_already_applied() -> None:
    assert decide_before_put([], BASE, snap([])) == "already_applied"


def test_decide_before_put_accepts_one_shot_iterables() -> None:
    remote: Iterator[dict[str, Any]] = iter(keitaro(TARGET))

    assert decide_before_put(remote, iter(BASE), snap(TARGET)) == "already_applied"


# --- decide_recovery ---


def recover(remote: list[OfferTriple], after: timedelta, snapshot: Snapshot | None = None) -> str:
    return decide_recovery(
        keitaro(remote),
        BASE,
        snap(TARGET) if snapshot is None else snapshot,
        ambiguous_at=AMBIGUOUS_AT,
        now=AMBIGUOUS_AT + after,
        settle_seconds=SETTLE,
    )


BEFORE_DEADLINE = [timedelta(0), timedelta(seconds=1), timedelta(seconds=SETTLE, microseconds=-1)]
FROM_DEADLINE = [timedelta(seconds=SETTLE), timedelta(seconds=SETTLE + 1), timedelta(days=1)]


@pytest.mark.parametrize("after", BEFORE_DEADLINE + FROM_DEADLINE)
def test_decide_recovery_confirms_snapshot_at_any_time(after: timedelta) -> None:
    assert recover(TARGET, after) == "confirm"


@pytest.mark.parametrize("after", BEFORE_DEADLINE)
def test_decide_recovery_base_is_settling_before_deadline(after: timedelta) -> None:
    assert recover(BASE, after) == "settling"


@pytest.mark.parametrize("after", FROM_DEADLINE)
def test_decide_recovery_base_is_resent_from_deadline(after: timedelta) -> None:
    assert recover(BASE, after) == "resend"


@pytest.mark.parametrize("after", BEFORE_DEADLINE + FROM_DEADLINE)
def test_decide_recovery_conflict_at_any_time(after: timedelta) -> None:
    assert recover(OTHER, after) == "conflict"


def test_decide_recovery_pin_only_confirms_without_waiting() -> None:
    assert recover(BASE, timedelta(0), snap(BASE, pin_only=True)) == "confirm"


def test_decide_recovery_accepts_one_shot_iterables() -> None:
    decision = decide_recovery(
        iter(keitaro(BASE)),
        iter(BASE),
        snap(TARGET),
        ambiguous_at=AMBIGUOUS_AT,
        now=AMBIGUOUS_AT + timedelta(seconds=SETTLE),
        settle_seconds=SETTLE,
    )

    assert decision == "resend"
