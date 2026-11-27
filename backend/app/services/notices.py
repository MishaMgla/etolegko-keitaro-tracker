"""Уведомление для пользователя: сервисы возвращают список, API отдаёт его без преобразования."""

from dataclasses import dataclass
from typing import Literal

NoticeLevel = Literal["info", "warning"]


@dataclass(frozen=True)
class Notice:
    level: NoticeLevel
    code: str
    text: str
