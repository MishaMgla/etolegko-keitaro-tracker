"""Единственный источник текущего времени: сервисы берут его только отсюда, тесты им управляют."""

from collections.abc import Callable
from datetime import UTC, datetime

Clock = Callable[[], datetime]


def _system_clock() -> datetime:
    return datetime.now(UTC)


_clock: Clock = _system_clock


def now() -> datetime:
    """Текущий момент: aware `datetime` в UTC."""
    value = _clock()
    if value.utcoffset() is None:
        raise ValueError("Часы вернули дату без часового пояса")
    return value.astimezone(UTC)


def set_clock(fn: Clock) -> None:
    """Подменить источник времени."""
    global _clock
    _clock = fn


def reset_clock() -> None:
    """Вернуть системные часы."""
    global _clock
    _clock = _system_clock
