"""Собственные типы колонок."""

from datetime import UTC, datetime

from sqlalchemy import Dialect, String
from sqlalchemy.types import TypeDecorator

# Длина строки `YYYY-MM-DDTHH:MM:SS.ffffffZ`.
UTC_DATETIME_LENGTH = 27


class UTCDateTime(TypeDecorator[datetime]):
    """Момент времени в UTC, хранится ISO-строкой фиксированной длины (сортируется как строка)."""

    impl = String
    cache_ok = True

    def __init__(self) -> None:
        super().__init__(UTC_DATETIME_LENGTH)

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("UTCDateTime не принимает дату без часового пояса")
        naive_utc = value.astimezone(UTC).replace(tzinfo=None)
        # isoformat, а не strftime: он дополняет год нулями до четырёх знаков.
        return naive_utc.isoformat(timespec="microseconds") + "Z"

    def process_result_value(self, value: str | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return datetime.fromisoformat(value).astimezone(UTC)
