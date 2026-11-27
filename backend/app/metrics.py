"""Метрики Prometheus (`docs/implementation/07-observability.md`, «Метрики»).

Заглушки: функции счётчиков ничего не делают, `/metrics` отвечает 501. Наполняет W2-08.
"""

from typing import Literal

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse

PushMetricResult = Literal["ok", "conflict", "failed", "recovered", "outcome_unknown"]
CreateMetricResult = Literal["ok", "rolled_back", "rollback_failed"]


def install(app: FastAPI) -> None:
    """Подключить сбор HTTP-метрик и `GET /metrics`. Вызывается при сборке приложения."""
    # Импорт внутри функции: метрики вызывает клиент Keitaro, от которого зависит `app.api.deps`.
    from app.api.deps import api_router, stub

    router = api_router(tags=["system"])

    @router.get("/metrics", response_class=PlainTextResponse)
    @stub
    async def metrics() -> str:
        """Метрики в текстовом формате Prometheus."""
        raise NotImplementedError

    app.include_router(router)


def observe_keitaro_call(
    method: str, path_template: str, status: int | None, duration_seconds: float
) -> None:
    """Учесть вызов Keitaro; `status` равен None, если ответа не было."""


def inc_push(result: PushMetricResult) -> None:
    """Учесть исход публикации."""


def inc_create(result: CreateMetricResult) -> None:
    """Учесть исход создания кампании."""


def inc_frontend_errors(n: int) -> None:
    """Учесть принятые ошибки фронта."""
