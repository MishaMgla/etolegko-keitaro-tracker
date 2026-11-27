"""Слияние Fetch: `parse_remote` и `merge` (правила — `docs/plan/features.md`, «Fetch (слияние)»)."""

from typing import Any

import pytest

from app.services.merge import RawStream, RemoteOffer, parse_remote

# --- parse_remote ---


def _row(offer_id: int, state: str = "active", share: int = 100, binding_id: int = 1) -> dict[str, Any]:
    """Строка `offers[]` в форме ответа Keitaro, со служебными полями."""
    return {
        "id": binding_id,
        "stream_id": 1174,
        "offer_id": offer_id,
        "state": state,
        "share": share,
        "created_at": "2026-11-27 07:59:51",
        "updated_at": "2026-11-27 07:59:51",
    }


def _raw(*offers: dict[str, Any], schema: str = "landings") -> RawStream:
    return RawStream(stream_id=1174, schema=schema, offers=list(offers))


def test_parse_remote_clean() -> None:
    raw = _raw(_row(2, "disabled", 40, binding_id=11), _row(1, "active", 60, binding_id=10))

    offers, problems = parse_remote(raw)

    assert problems == []
    assert offers == [RemoteOffer(2, "disabled", 40, 11), RemoteOffer(1, "active", 60, 10)]


def test_parse_remote_empty() -> None:
    assert parse_remote(_raw()) == ([], [])


@pytest.mark.parametrize(
    ("raw", "expected_problems", "expected_offers"),
    [
        pytest.param(
            _raw(_row(1, share=70, binding_id=10), _row(1, share=30, binding_id=11), _row(2, binding_id=12)),
            ["duplicates"],
            [RemoteOffer(1, "active", 70, 10), RemoteOffer(2, "active", 100, 12)],
            id="duplicates-first-row-wins",
        ),
        pytest.param(
            _raw(_row(1, "weird", 50, binding_id=10), _row(2, share=50, binding_id=11)),
            ["invalid_state"],
            [RemoteOffer(1, "disabled", 50, 10), RemoteOffer(2, "active", 50, 11)],
            id="unknown-state-kept-read-only",
        ),
        pytest.param(
            _raw({"id": 10, "offer_id": 1, "share": 100}),
            ["invalid_state"],
            [RemoteOffer(1, "disabled", 100, 10)],
            id="missing-state",
        ),
        pytest.param(_raw(schema="redirect"), ["not_landings"], [], id="not-landings"),
        pytest.param(
            _raw(_row(1, binding_id=10), _row(1, "weird", binding_id=11), schema="redirect"),
            ["duplicates", "invalid_state", "not_landings"],
            [RemoteOffer(1, "active", 100, 10)],
            id="all-problems-state-of-dropped-duplicate-checked",
        ),
        pytest.param(
            _raw(_row(1, binding_id=10), _row(1, binding_id=11), _row(1, binding_id=12)),
            ["duplicates"],
            [RemoteOffer(1, "active", 100, 10)],
            id="triple-reported-once",
        ),
    ],
)
def test_parse_remote_problems(
    raw: RawStream, expected_problems: list[str], expected_offers: list[RemoteOffer]
) -> None:
    offers, problems = parse_remote(raw)

    assert problems == expected_problems
    assert offers == expected_offers


def test_parse_remote_does_not_mutate_input() -> None:
    rows = [_row(1, "weird"), _row(1)]
    expected = [dict(row) for row in rows]
    raw = RawStream(stream_id=1174, schema="landings", offers=rows)

    parse_remote(raw)

    assert raw.offers is rows
    assert rows == expected
