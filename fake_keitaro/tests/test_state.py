"""Состояние в памяти, сид и счётчики ID."""

import importlib
import json
from pathlib import Path

import pytest

import fake_keitaro.app as app_module
from fake_keitaro.app import create_app
from fake_keitaro.seed import DEFAULT_SEED_DIR, load_catalog
from fake_keitaro.state import FakeState

FIXTURES = Path(__file__).resolve().parents[2] / "docs" / "keitaro-api" / "fixtures"
SEED_FILES = ["offers.json", "groups.json", "domains.json", "traffic_sources.json"]


@pytest.mark.parametrize("name", SEED_FILES)
def test_seed_matches_fixtures(name: str) -> None:
    seed = json.loads((DEFAULT_SEED_DIR / name).read_text(encoding="utf-8"))
    fixture = json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    assert seed == fixture


def test_catalog_loaded() -> None:
    catalog = load_catalog()

    assert len(catalog.offers) == 170
    assert catalog.offers[0]["id"] == 18001
    assert [group["id"] for group in catalog.groups] == [10332]
    assert [domain["id"] for domain in catalog.domains] == [1813]
    assert [source["id"] for source in catalog.traffic_sources] == [836]


def test_custom_seed_dir(tmp_path: Path) -> None:
    for name in SEED_FILES:
        (tmp_path / name).write_text('[{"id": 1}]', encoding="utf-8")

    state: FakeState = create_app(seed_dir=tmp_path).state.fake

    assert state.catalog.offers == [{"id": 1}]


def test_default_seed_does_not_depend_on_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Сид лежит в каталоге проекта fake: фикстуры из `docs/` и текущий каталог не нужны."""
    monkeypatch.chdir(tmp_path)

    state: FakeState = create_app().state.fake

    assert DEFAULT_SEED_DIR == Path(__file__).resolve().parents[1] / "seed"
    assert len(state.catalog.offers) == 170


def test_seed_must_be_list_of_objects(tmp_path: Path) -> None:
    for name in SEED_FILES:
        (tmp_path / name).write_text('{"id": 1}', encoding="utf-8")

    with pytest.raises(ValueError, match="offers.json"):
        load_catalog(tmp_path)


def test_id_counters_and_reset() -> None:
    state = FakeState(load_catalog())

    def take() -> list[int]:
        return [state.next_campaign_id(), state.next_stream_id(), state.next_binding_id()]

    assert take() == [1000, 5000, 9000]
    assert take() == [1001, 5001, 9001]
    state.campaigns[1000] = {"id": 1000}
    state.streams[5000] = {"id": 5000}
    state.record_call("GET", "/campaigns")

    state.reset()

    assert state.snapshot() == {"campaigns": [], "streams": []}
    assert state.calls == []
    assert take() == [1000, 5000, 9000]


def test_standalone_ids_change_with_start_time_and_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    def ids(state: FakeState) -> list[int]:
        return [
            state.next_campaign_id(),
            state.next_stream_id(),
            state.next_binding_id(),
            state.next_filter_id(),
        ]

    monkeypatch.setattr("time.time_ns", lambda: 1_000_000)
    first: FakeState = importlib.reload(app_module).app.state.fake
    assert ids(first) == [2000, 6000, 10000, 8000]
    first.reset()
    assert ids(first) == [2000, 6000, 10000, 8000]
    monkeypatch.setattr("time.time_ns", lambda: 2_000_000)
    second: FakeState = importlib.reload(app_module).app.state.fake
    assert ids(second) == [3000, 7000, 11000, 9000]
    assert ids(create_app().state.fake) == [1000, 5000, 9000, 7000]


def test_journal_keeps_order_and_late_status() -> None:
    state = FakeState(load_catalog())
    first = state.record_call("PUT", "/streams/5000")
    state.record_call("GET", "/campaigns", "limit=10")
    first.status = 200

    assert state.calls_snapshot() == [
        {"method": "PUT", "path": "/streams/5000", "query": "", "status": 200},
        {"method": "GET", "path": "/campaigns", "query": "limit=10", "status": None},
    ]


def test_snapshot_is_a_copy() -> None:
    state = FakeState(load_catalog())
    state.streams[5000] = {"id": 5000, "offers": [{"offer_id": 18001}]}

    state.snapshot()["streams"][0]["offers"].clear()

    assert state.streams[5000]["offers"] == [{"offer_id": 18001}]


def test_apps_do_not_share_state() -> None:
    first: FakeState = create_app().state.fake
    second: FakeState = create_app().state.fake

    first.campaigns[1] = {"id": 1}

    assert second.campaigns == {}


@pytest.mark.parametrize(
    ("env", "argument", "expected"),
    [
        (None, None, False),
        ("true", None, True),
        ("TRUE", None, True),
        ("1", None, True),
        ("false", None, False),
        ("true", False, False),
        (None, True, True),
    ],
)
def test_control_flag(
    monkeypatch: pytest.MonkeyPatch, env: str | None, argument: bool | None, expected: bool
) -> None:
    if env is None:
        monkeypatch.delenv("FAKE_CONTROL_ENABLED", raising=False)
    else:
        monkeypatch.setenv("FAKE_CONTROL_ENABLED", env)

    assert create_app(control_enabled=argument).state.control_enabled is expected
