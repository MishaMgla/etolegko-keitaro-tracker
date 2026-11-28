"""Правила управляемых сбоев и отложенные применения.

Здесь — какой сбой и когда срабатывает; как он выглядит для клиента — в `gateway`.
"""

import asyncio
from collections.abc import Coroutine
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

FaultMode = Literal[
    "timeout_before",
    "timeout_after_apply",
    "delayed_apply",
    "close_connection",
    "status_500",
    "status_502",
    "status_500_after_apply",
    "status_406_offer",
]

# Заведомо дольше таймаута клиента обёртки по умолчанию (10 с).
DEFAULT_DELAY_SECONDS = 15.0


class FaultRule(BaseModel):
    """Тело `POST /__fake__/faults`."""

    # Опечатка в имени поля не должна молча менять смысл сбоя.
    model_config = ConfigDict(extra="forbid")

    mode: FaultMode
    method: str = "*"
    # `fnmatch` по пути внутри Admin API (`*` захватывает и `/`).
    path: str = "*"
    times: int = Field(default=1, ge=1)
    # Задержка ответа: timeout_before, timeout_after_apply, delayed_apply.
    delay_seconds: float = Field(default=DEFAULT_DELAY_SECONDS, ge=0, allow_inf_nan=False)
    # Через сколько после запроса применяется изменение: delayed_apply.
    apply_after_seconds: float = Field(default=DEFAULT_DELAY_SECONDS, ge=0, allow_inf_nan=False)

    def matches(self, method: str, path: str, api_prefix: str) -> bool:
        """`path` — путь внутри Admin API; шаблон может быть задан и вместе с префиксом."""
        if self.method != "*" and self.method.upper() != method.upper():
            return False
        return fnmatchcase(path, self.path) or fnmatchcase(api_prefix + path, self.path)


@dataclass
class ActiveFault:
    rule: FaultRule
    remaining: int


def first_offer_id(body: Any) -> int | None:
    """ID первого оффера в теле запроса потока или None, если офферов в теле нет."""
    offers = body.get("offers") if isinstance(body, dict) else None
    if not isinstance(offers, list) or not offers or not isinstance(offers[0], dict):
        return None
    offer_id = offers[0].get("offer_id")
    return offer_id if isinstance(offer_id, int) else None


class FaultRegistry:
    """Активные правила в порядке добавления и задачи отложенного применения."""

    def __init__(self) -> None:
        self._faults: list[ActiveFault] = []
        self._pending: set[asyncio.Task[None]] = set()

    @property
    def active(self) -> bool:
        return bool(self._faults)

    def add(self, rule: FaultRule) -> None:
        self._faults.append(ActiveFault(rule, rule.times))

    def clear(self) -> None:
        """Снять правила. Уже сработавшие сбои (в том числе отложенное применение) доигрываются."""
        self._faults.clear()

    def take(self, method: str, path: str, api_prefix: str, body: Any) -> FaultRule | None:
        """Первое подходящее правило; тратит одно его срабатывание.

        `status_406_offer` подходит только запросу с офферами в теле: иначе ему нечего отклонять.
        """
        for fault in self._faults:
            if not fault.rule.matches(method, path, api_prefix):
                continue
            if fault.rule.mode == "status_406_offer" and first_offer_id(body) is None:
                continue
            fault.remaining -= 1
            if not fault.remaining:
                self._faults.remove(fault)
            return fault.rule
        return None

    def schedule(self, coroutine: Coroutine[Any, Any, None]) -> None:
        """Запустить отложенное применение так, чтобы `reset` и остановка могли его отменить."""
        task = asyncio.create_task(coroutine)
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    def reset(self) -> None:
        """Снять правила и отменить всё, что ещё не применилось."""
        self.clear()
        for task in self._pending:
            task.cancel()

    def snapshot(self) -> list[dict[str, Any]]:
        return [fault.rule.model_dump() | {"remaining": fault.remaining} for fault in self._faults]
