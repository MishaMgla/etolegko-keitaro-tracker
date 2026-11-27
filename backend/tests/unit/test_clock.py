import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import clock

APP_DIR = Path(__file__).resolve().parents[2] / "app"


@pytest.fixture(autouse=True)
def restore_clock() -> Iterator[None]:
    yield
    clock.reset_clock()


def test_now_is_aware_utc() -> None:
    before = datetime.now(UTC)
    value = clock.now()
    after = datetime.now(UTC)

    assert value.tzinfo is UTC
    assert before <= value <= after


def test_set_clock_replaces_time() -> None:
    frozen = datetime(2030, 1, 2, 3, 4, 5, tzinfo=UTC)

    clock.set_clock(lambda: frozen)

    assert clock.now() == frozen


def test_set_clock_result_is_converted_to_utc() -> None:
    moscow = datetime(2030, 1, 2, 3, 0, tzinfo=timezone(timedelta(hours=3)))
    clock.set_clock(lambda: moscow)

    value = clock.now()

    assert value == moscow
    assert value.tzinfo is UTC
    assert value.hour == 0


def test_naive_clock_is_rejected() -> None:
    clock.set_clock(lambda: datetime(2030, 1, 2))

    with pytest.raises(ValueError, match="без часового пояса"):
        clock.now()


def test_reset_clock_restores_system_time() -> None:
    clock.set_clock(lambda: datetime(2000, 1, 1, tzinfo=UTC))
    clock.reset_clock()

    assert abs(clock.now() - datetime.now(UTC)) < timedelta(seconds=5)


def test_only_clock_module_reads_system_time() -> None:
    forbidden = re.compile(r"\b(datetime|date)\.(now|utcnow|today)\(|\btime\.time\(")
    offenders = [
        str(path.relative_to(APP_DIR))
        for path in APP_DIR.rglob("*.py")
        if path != APP_DIR / "clock.py" and forbidden.search(path.read_text(encoding="utf-8"))
    ]

    assert offenders == []
