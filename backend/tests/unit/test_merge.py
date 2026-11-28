"""Слияние Fetch: `parse_remote` и `merge` (правила — `docs/plan/features.md`, «Fetch (слияние)»)."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.services.merge import BindingState, MergeResult, RawStream, RemoteOffer, merge, parse_remote

A, B, C = 1, 2, 3

# (status, share, pinned)
Layer = tuple[str, int, bool]


def _binding(
    offer_id: int, draft: Layer, base: Layer | None = None, sort_order: int | None = None
) -> BindingState:
    """Привязка; без `base` черновик совпадает с базой."""
    base = draft if base is None else base
    return BindingState(
        offer_id=offer_id,
        sort_order=offer_id - 1 if sort_order is None else sort_order,
        offer_name=f"Offer {offer_id}",
        status=draft[0],
        share=draft[1],
        pinned=draft[2],
        base_status=base[0],
        base_share=base[1],
        base_pinned=base[2],
    )


def _k(offer_id: int, share: int, state: str = "active") -> RemoteOffer:
    assert state in ("active", "disabled")
    return RemoteOffer(offer_id, "active" if state == "active" else "disabled", share, 1000 + offer_id)


def _merge(
    local: Sequence[BindingState], remote: Sequence[RemoteOffer], normalize_pending: bool = False
) -> MergeResult:
    return merge(local, remote, {}, normalize_pending)


def _draft(row: BindingState) -> Layer:
    return row.status, row.share, row.pinned


def _base(row: BindingState) -> Layer:
    return row.base_status, row.base_share, row.base_pinned


def _by_id(result: MergeResult) -> dict[int, BindingState]:
    return {row.offer_id: row for row in result.bindings}


def _published_ab() -> list[BindingState]:
    """База `A50/B50`, черновик совпадает с ней."""
    return [_binding(A, ("active", 50, False)), _binding(B, ("active", 50, False))]


def _ab_with_local_c() -> list[BindingState]:
    """База `A50/B50`, локально добавлен C: черновик `A34/B33/C33`."""
    return [
        _binding(A, ("active", 34, False), ("active", 50, False)),
        _binding(B, ("active", 33, False), ("active", 50, False)),
        _binding(C, ("active", 33, False), ("none", 0, False)),
    ]


# --- Таблица переходов ---

# Каждый параметр — строка «Таблицы переходов» из `docs/plan/features.md`; номер — порядковый номер
# строки в таблице. (старая база, старый черновик, K, новая база, новый черновик). K: (state, share)
# или None — оффера в Keitaro нет.
TRANSITIONS = [
    # Строка 1: active | active | есть → active (доля K) | active.
    pytest.param(
        ("active", 50, False), ("active", 50, False), ("active", 70),
        ("active", 70, False), ("active", 70, False),
        id="01-active-active-present",
    ),
    # Строка 2: active | active | нет → removed | removed.
    pytest.param(
        ("active", 50, False), ("active", 50, False), None,
        ("removed", 0, False), ("removed", 0, False),
        id="02-active-active-absent",
    ),
    # Строка 3: active | removed | нет → removed | removed.
    pytest.param(
        ("active", 50, False), ("removed", 0, False), None,
        ("removed", 0, False), ("removed", 0, False),
        id="03-active-removed-absent",
    ),
    # Строка 4: active | removed | есть → active | removed.
    pytest.param(
        ("active", 50, False), ("removed", 0, False), ("active", 70),
        ("active", 70, False), ("removed", 0, False),
        id="04-active-removed-present",
    ),
    # Строка 5: removed | removed | есть → active | active.
    pytest.param(
        ("removed", 0, False), ("removed", 0, False), ("active", 70),
        ("active", 70, False), ("active", 70, False),
        id="05-removed-removed-present",
    ),
    # Строка 6: removed | active | есть → active | active.
    pytest.param(
        ("removed", 0, False), ("active", 100, False), ("active", 70),
        ("active", 70, False), ("active", 70, False),
        id="06-removed-active-present",
    ),
    # Строка 7: removed | active | нет → removed | active (локальный Bring back ждёт Push).
    pytest.param(
        ("removed", 0, False), ("active", 100, False), None,
        ("removed", 0, False), ("active", 100, False),
        id="07-removed-active-absent",
    ),
    # Строка 8: none | active | нет → none | active (наше добавление ждёт Push).
    pytest.param(
        ("none", 0, False), ("active", 100, False), None,
        ("none", 0, False), ("active", 100, False),
        id="08-none-active-absent",
    ),
    # Строка 9: none | active | есть → active | active.
    pytest.param(
        ("none", 0, False), ("active", 100, False), ("active", 70),
        ("active", 70, False), ("active", 70, False),
        id="09-none-active-present",
    ),
    # Строка 10: active | active или removed | есть, disabled → disabled | disabled (pin снят).
    pytest.param(
        ("active", 50, True), ("active", 50, True), ("disabled", 20),
        ("disabled", 20, False), ("disabled", 20, False),
        id="10-active-active-disabled",
    ),
    pytest.param(
        ("active", 50, False), ("removed", 0, False), ("disabled", 20),
        ("disabled", 20, False), ("disabled", 20, False),
        id="10-active-removed-disabled",
    ),
    # Строка 11: disabled | disabled | есть, active → active | active (без pin).
    pytest.param(
        ("disabled", 20, False), ("disabled", 20, False), ("active", 70),
        ("active", 70, False), ("active", 70, False),
        id="11-disabled-disabled-active",
    ),
    # Строка 12: disabled | disabled | нет → removed | removed.
    pytest.param(
        ("disabled", 20, False), ("disabled", 20, False), None,
        ("removed", 0, False), ("removed", 0, False),
        id="12-disabled-disabled-absent",
    ),
    # Строка 13: — | — | есть → как в K | как в K (новый оффер из Keitaro).
    pytest.param(
        None, None, ("active", 70),
        ("active", 70, False), ("active", 70, False),
        id="13-new-active",
    ),
    pytest.param(
        None, None, ("disabled", 20),
        ("disabled", 20, False), ("disabled", 20, False),
        id="13-new-disabled",
    ),
]  # fmt: skip


@pytest.mark.parametrize(("old_base", "old_draft", "k", "new_base", "new_draft"), TRANSITIONS)
def test_transition_table(
    old_base: Layer | None,
    old_draft: Layer | None,
    k: tuple[str, int] | None,
    new_base: Layer,
    new_draft: Layer,
) -> None:
    local = [] if old_draft is None else [_binding(A, old_draft, old_base)]
    remote = [] if k is None else [_k(A, k[1], k[0])]

    [row] = _merge(local, remote).bindings

    assert _base(row) == new_base
    assert _draft(row) == new_draft


# --- disabled ---


def test_disabled_overrides_local_remove() -> None:
    local = [
        _binding(A, ("removed", 0, False), ("active", 50, True)),
        _binding(B, ("active", 100, False), ("active", 50, False)),
    ]

    result = _merge(local, [_k(A, 30, "disabled"), _k(B, 70)])

    a = _by_id(result)[A]
    assert _draft(a) == ("disabled", 30, False)
    assert _base(a) == ("disabled", 30, False)
    assert result.needs_recompute is False


def test_disabled_takes_share_from_keitaro_when_recompute_needed() -> None:
    result = _merge(_ab_with_local_c(), [_k(A, 20, "disabled"), _k(B, 80)])

    assert result.needs_recompute is True
    assert _draft(_by_id(result)[A]) == ("disabled", 20, False)


def test_disabled_back_to_active() -> None:
    local = [_binding(A, ("disabled", 20, False))]

    result = _merge(local, [_k(A, 100)])

    [a] = result.bindings
    assert _draft(a) == ("active", 100, False)
    assert _base(a) == ("active", 100, False)
    assert result.needs_recompute is False


# --- Контрпримеры features.md ---


def test_counterexample_deleted_in_keitaro() -> None:
    result = _merge(_ab_with_local_c(), [_k(B, 100)])

    rows = _by_id(result)
    assert _draft(rows[A]) == ("removed", 0, False)
    assert _base(rows[A]) == ("removed", 0, False)
    assert (rows[B].status, _base(rows[B])) == ("active", ("active", 100, False))
    assert (rows[C].status, rows[C].base_status) == ("active", "none")
    assert result.needs_recompute is True


def test_counterexample_coinciding_add() -> None:
    result = _merge(_ab_with_local_c(), [_k(A, 60), _k(B, 30), _k(C, 10)], normalize_pending=False)

    assert result.needs_recompute is False
    assert [(row.offer_id, row.share) for row in result.bindings] == [(A, 60), (B, 30), (C, 10)]
    # Поток «белый»: черновик ни в чём не отличается от базы.
    assert all(_draft(row) == _base(row) for row in result.bindings)


def test_counterexample_normalize_survives_fetch() -> None:
    local = [
        _binding(A, ("active", 50, False), ("active", 50, False)),
        _binding(B, ("active", 50, False), ("active", 40, False)),
    ]

    result = _merge(local, [_k(A, 50), _k(B, 40)], normalize_pending=True)

    assert result.needs_recompute is True
    assert result.base_changed is False
    # Доли черновика не откатываются к базе: их пересчитает вызывающий сервис.
    assert [row.share for row in result.bindings] == [50, 50]


# --- needs_recompute и доли ---


def test_normalize_pending_triggers_recompute() -> None:
    assert _merge(_published_ab(), [_k(A, 50), _k(B, 50)], normalize_pending=False).needs_recompute is False
    assert _merge(_published_ab(), [_k(A, 50), _k(B, 50)], normalize_pending=True).needs_recompute is True


def test_share_only_difference_takes_keitaro_shares() -> None:
    local = [
        _binding(A, ("active", 90, False), ("active", 50, False)),
        _binding(B, ("active", 10, False), ("active", 50, False)),
    ]

    result = _merge(local, [_k(A, 60), _k(B, 30)])

    assert result.needs_recompute is False
    # Сумма из Keitaro может быть не 100 — она берётся как есть.
    assert [row.share for row in result.bindings] == [60, 30]


@pytest.mark.parametrize(
    ("draft_pinned", "base_pinned"),
    [pytest.param(True, False, id="local-pin"), pytest.param(False, True, id="local-unpin")],
)
def test_pin_difference_triggers_recompute(draft_pinned: bool, base_pinned: bool) -> None:
    local = [
        _binding(A, ("active", 70, draft_pinned), ("active", 50, base_pinned)),
        _binding(B, ("active", 30, False), ("active", 50, False)),
    ]

    result = _merge(local, [_k(A, 55), _k(B, 45)])

    a = _by_id(result)[A]
    assert result.needs_recompute is True
    assert _draft(a) == ("active", 70, draft_pinned)
    assert _base(a) == ("active", 55, base_pinned)


def test_published_pin_survives_external_share_change() -> None:
    local = [_binding(A, ("active", 60, True)), _binding(B, ("active", 40, False))]

    result = _merge(local, [_k(A, 70), _k(B, 30)])

    assert result.needs_recompute is False
    assert _draft(_by_id(result)[A]) == ("active", 70, True)
    assert _base(_by_id(result)[A]) == ("active", 70, True)


def test_pinned_cleared_when_removed_externally() -> None:
    local = [_binding(A, ("active", 60, True)), _binding(B, ("active", 40, False))]

    result = _merge(local, [_k(B, 100)])

    a = _by_id(result)[A]
    assert _draft(a) == ("removed", 0, False)
    assert _base(a) == ("removed", 0, False)


# --- Новые офферы, дубли ---


def test_new_offer_appended() -> None:
    local = [
        _binding(A, ("active", 100, False), sort_order=4),
        _binding(B, ("removed", 0, False), sort_order=7),
    ]
    remote = [_k(20, 10), _k(A, 60), _k(10, 30)]

    result = merge(local, remote, {20: "Named offer"}, False)

    assert [(row.offer_id, row.sort_order, row.offer_name) for row in result.bindings] == [
        (A, 4, "Offer 1"),
        (B, 7, "Offer 2"),
        (20, 8, "Named offer"),
        (10, 9, "Оффер 10"),
    ]


def test_first_import_numbers_from_zero() -> None:
    result = _merge([], [_k(B, 60), _k(A, 40)])

    assert [(row.offer_id, row.sort_order) for row in result.bindings] == [(B, 0), (A, 1)]
    assert result.needs_recompute is False
    assert result.base_changed is True


def test_existing_offer_name_is_kept() -> None:
    result = merge(_published_ab(), [_k(A, 50), _k(B, 50)], {A: "Renamed"}, False)

    assert result.bindings[0].offer_name == "Offer 1"


def test_duplicates_reported_and_first_row_wins() -> None:
    result = _merge([], [_k(A, 70), _k(B, 10), _k(A, 20), _k(A, 5)])

    assert result.duplicates == [A]
    assert [(row.offer_id, row.share) for row in result.bindings] == [(A, 70), (B, 10)]


def test_no_duplicates() -> None:
    assert _merge(_published_ab(), [_k(A, 50), _k(B, 50)]).duplicates == []


# --- События и идемпотентность ---


def test_external_changes_content() -> None:
    result = _merge(_published_ab(), [_k(B, 80), _k(C, 20)])

    assert result.base_changed is True
    assert result.external_changes == [
        {
            "offer_id": A,
            "before": {"status": "active", "share": 50},
            "after": {"status": "removed", "share": 0},
        },
        {
            "offer_id": B,
            "before": {"status": "active", "share": 50},
            "after": {"status": "active", "share": 80},
        },
        {"offer_id": C, "before": {"status": "none", "share": 0}, "after": {"status": "active", "share": 20}},
    ]


def test_external_changes_status_only() -> None:
    result = _merge([_binding(A, ("active", 100, False))], [_k(A, 100, "disabled")])

    assert result.external_changes == [
        {
            "offer_id": A,
            "before": {"status": "active", "share": 100},
            "after": {"status": "disabled", "share": 100},
        }
    ]


def test_local_edits_alone_do_not_change_base() -> None:
    result = _merge(_ab_with_local_c(), [_k(A, 50), _k(B, 50)])

    assert result.base_changed is False
    assert result.external_changes == []
    assert [row.share for row in result.bindings] == [34, 33, 33]


@pytest.mark.parametrize(
    ("local", "remote", "normalize_pending"),
    [
        pytest.param(_published_ab(), [_k(B, 100)], False, id="deleted"),
        pytest.param(_ab_with_local_c(), [_k(B, 100)], False, id="deleted-with-local-add"),
        pytest.param(_ab_with_local_c(), [_k(A, 60), _k(B, 30), _k(C, 10)], False, id="coinciding-add"),
        pytest.param(_published_ab(), [_k(A, 20, "disabled"), _k(C, 80)], False, id="disabled-and-new"),
        pytest.param(_published_ab(), [_k(A, 50), _k(B, 40)], True, id="normalize"),
    ],
)
def test_idempotent(local: list[BindingState], remote: list[RemoteOffer], normalize_pending: bool) -> None:
    first = _merge(local, remote, normalize_pending)

    second = _merge(first.bindings, remote, normalize_pending)

    assert second.base_changed is False
    assert second.external_changes == []
    assert second.bindings == first.bindings
    assert second.needs_recompute is first.needs_recompute


def test_merge_does_not_mutate_input() -> None:
    local = _ab_with_local_c()
    remote = [_k(B, 100), _k(4, 0)]
    names = {4: "Four"}
    expected = ([replace(row) for row in local], list(remote), dict(names))

    result = merge(local, remote, names, False)

    assert (local, remote, names) == expected
    assert result.bindings is not local


# --- Инварианты на произвольных состояниях ---

_shares = st.integers(0, 100)


@st.composite
def _layers(draw: st.DrawFn) -> tuple[Layer, Layer]:
    """(черновик, база) в пределах ограничений таблицы `stream_offers`."""
    base_status = draw(st.sampled_from(["active", "removed", "disabled", "none"]))
    if base_status == "disabled":
        layer = ("disabled", draw(_shares), False)
        return layer, layer
    if base_status == "active":
        base = ("active", draw(_shares), draw(st.booleans()))
    else:
        base = (base_status, 0, False)
    # Неопубликованная привязка при Remove удаляется из БД: черновик у неё всегда активен.
    if base_status != "none" and draw(st.booleans()):
        return ("removed", 0, False), base
    return ("active", draw(_shares), draw(st.booleans())), base


@st.composite
def _states(draw: st.DrawFn) -> tuple[list[BindingState], list[RemoteOffer], bool]:
    offer_ids = st.integers(1, 8)
    local_ids = draw(st.lists(offer_ids, unique=True, max_size=6))
    local = [_binding(offer_id, *draw(_layers()), sort_order=i) for i, offer_id in enumerate(local_ids)]
    remote = [
        _k(offer_id, draw(_shares), draw(st.sampled_from(["active", "disabled"])))
        for offer_id in draw(st.lists(offer_ids, unique=True, max_size=6))
    ]
    return local, remote, draw(st.booleans())


@settings(max_examples=500, deadline=None)
@given(_states())
def test_invariants(state: tuple[list[BindingState], list[RemoteOffer], bool]) -> None:
    local, remote, normalize_pending = state
    old = {row.offer_id: row for row in local}
    in_keitaro = {offer.offer_id: offer for offer in remote}

    result = _merge(local, remote, normalize_pending)
    rows = _by_id(result)

    assert set(rows) == set(old) | set(in_keitaro)
    assert len({row.sort_order for row in result.bindings}) == len(result.bindings)
    for offer_id, row in rows.items():
        # Ограничения CHECK таблицы `stream_offers`.
        assert row.status in ("active", "removed", "disabled")
        assert not (row.status != "active" and row.pinned)
        assert not (row.base_status in ("removed", "disabled") and row.base_pinned)
        assert row.status != "removed" or row.share == 0
        assert row.base_status not in ("removed", "none") or row.base_share == 0
        offer = in_keitaro.get(offer_id)
        if offer is None:
            assert row.base_status in ("removed", "none")
            assert row.status != "disabled"
            before = old[offer_id]
            # Удалённый в Keitaro оффер не возвращается в трафик, если пользователь его членство не менял.
            if before.status == before.base_status:
                assert row.status == "removed"
        else:
            assert (row.base_status, row.base_share) == (offer.state, offer.share)
            # `disabled` в обоих слоях только вместе и только по воле Keitaro.
            assert (row.status == "disabled") is (offer.state == "disabled")
        if not result.needs_recompute:
            assert (row.status, row.share, row.pinned) == (row.base_status, row.base_share, row.base_pinned)

    again = _merge(result.bindings, remote, normalize_pending)
    assert (again.bindings, again.base_changed) == (result.bindings, False)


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
            [RemoteOffer(2, "active", 50, 11)],
            id="unknown-state-dropped",
        ),
        pytest.param(
            _raw({"id": 10, "offer_id": 1, "share": 100}),
            ["invalid_state"],
            [],
            id="missing-state",
        ),
        pytest.param(
            _raw(_row(1, "weird", binding_id=10), _row(1, binding_id=11)),
            ["duplicates", "invalid_state"],
            [],
            id="invalid-first-duplicate-not-replaced-by-later-row",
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


def test_invalid_state_response_keeps_local_remove() -> None:
    """Регрессия: ответ с неизвестным `state` не должен отменить локальный Remove и снять pin."""
    local = [
        _binding(A, ("removed", 0, False), ("active", 50, True)),
        _binding(B, ("active", 100, False), ("active", 50, False)),
    ]
    snapshot = list(local)

    offers, problems = parse_remote(_raw(_row(A, "weird", 50), _row(B, share=50, binding_id=2)))

    assert problems == ["invalid_state"]
    assert [offer.offer_id for offer in offers] == [B]
    # Проблемы есть — вызывающий не сливает: черновик и база (включая pin) остаются как были.
    assert local == snapshot

    offers, problems = parse_remote(_raw(_row(A, share=50), _row(B, share=50, binding_id=2)))
    assert problems == []
    a = _by_id(_merge(local, offers))[A]

    assert _draft(a) == ("removed", 0, False)
    assert _base(a) == ("active", 50, True)


def test_parse_remote_does_not_mutate_input() -> None:
    rows = [_row(1, "weird"), _row(1)]
    expected = [dict(row) for row in rows]
    raw = RawStream(stream_id=1174, schema="landings", offers=rows)

    parse_remote(raw)

    assert raw.offers is rows
    assert rows == expected


def test_parse_remote_invalid_shape_flags_problem_without_crash() -> None:
    raw = RawStream(
        stream_id=1,
        schema="landings",
        offers=[
            None,
            {"offer_id": 1, "state": "active"},
            {"offer_id": "x", "id": 2, "state": "active", "share": 10},
            {"offer_id": 3, "id": 3, "state": "active", "share": 101},
            {"offer_id": 4, "id": 4, "state": "active", "share": 50},
        ],
    )
    remote, problems = parse_remote(raw)
    assert "invalid_shape" in problems
    assert [r.offer_id for r in remote] == [4]
