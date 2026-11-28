"""Метрики Prometheus (`docs/implementation/07-observability.md`, «Метрики»).

Реестр свой, не глобальный `prometheus_client.REGISTRY`. Функции счётчиков пишут в реестр, созданный
последним вызовом `install` (до первого вызова — в реестр, созданный при импорте модуля).
"""

from typing import Literal, get_args

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse, Response
from fastapi.routing import iter_route_contexts
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest
from prometheus_fastapi_instrumentator import Instrumentator
from prometheus_fastapi_instrumentator import metrics as http_metrics

PushMetricResult = Literal["ok", "conflict", "failed", "recovered", "outcome_unknown"]
CreateMetricResult = Literal["ok", "rolled_back", "rollback_failed"]

# Значение метки `status`, когда ответа от Keitaro не было.
_NO_RESPONSE = "none"
# Значение метки `handler` для пути вне маршрутов приложения (так же его называет инструментатор).
_UNTEMPLATED = "none"


class _AppMetrics:
    """Реестр одного приложения и его бизнес-метрики."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.keitaro_requests = Counter(
            "keitaro_requests_total",
            "Вызовы API Keitaro.",
            ("method", "path_template", "status"),
            registry=self.registry,
        )
        self.keitaro_duration = Histogram(
            "keitaro_request_duration_seconds",
            "Длительность вызовов API Keitaro.",
            ("method", "path_template"),
            registry=self.registry,
        )
        self.push = Counter("editor_push_total", "Исходы публикации.", ("result",), registry=self.registry)
        self.create = Counter(
            "campaign_create_total", "Исходы создания кампании.", ("result",), registry=self.registry
        )
        self.frontend_errors = Counter(
            "frontend_errors_total", "Принятые ошибки фронта.", registry=self.registry
        )
        # Все исходы видны с нулём сразу: иначе `rate()` и `increase()` пропустят первое событие.
        for push_result in get_args(PushMetricResult):
            self.push.labels(push_result)
        for create_result in get_args(CreateMetricResult):
            self.create.labels(create_result)


_current = _AppMetrics()


def _check_result(result: str, allowed: tuple[str, ...]) -> None:
    if result not in allowed:
        raise ValueError(f"Неизвестный исход {result!r}; допустимы: {', '.join(allowed)}")


def _instrument_http(app: FastAPI, registry: CollectorRegistry) -> None:
    """Стандартные HTTP-метрики; метка `handler` — только шаблон маршрута, `/metrics` не учитывается."""
    record = http_metrics.default(registry=registry)
    if record is None:
        raise RuntimeError("HTTP-метрики в этом реестре уже зарегистрированы")

    def record_by_template(info: http_metrics.Info) -> None:
        # Для пути с лишним или недостающим «/» инструментатор отдаёт вместо шаблона сам путь, вместе
        # с ID. Маршруты читаются здесь: роутеры подключаются уже после `install`.
        if info.modified_handler not in {route.path for route in iter_route_contexts(app.routes)}:
            info.modified_handler = _UNTEMPLATED
        record(info)

    instrumentator = Instrumentator(registry=registry, excluded_handlers=["^/metrics$"])
    instrumentator.add(record_by_template).instrument(app)


def install(app: FastAPI) -> None:
    """Подключить сбор HTTP-метрик и `GET /metrics`. Вызывается при сборке приложения.

    Каждый вызов заводит новый реестр: счётчики начинаются с нуля.
    """
    # Импорт внутри функции: метрики вызывает клиент Keitaro, от которого зависит `app.api.deps`.
    from app.api.deps import api_router

    global _current
    current = _current = _AppMetrics()
    router = api_router(tags=["system"])

    @router.get("/metrics", response_class=PlainTextResponse)
    async def metrics() -> Response:
        """Метрики в текстовом формате Prometheus."""
        return Response(generate_latest(current.registry), media_type=CONTENT_TYPE_LATEST)

    app.include_router(router)
    _instrument_http(app, current.registry)


def observe_keitaro_call(
    method: str, path_template: str, status: int | None, duration_seconds: float
) -> None:
    """Учесть вызов Keitaro; `status` равен None, если ответа не было.

    `path_template` — шаблон вида `/streams/{id}`: его задаёт клиент, из URL он здесь не выводится.
    """
    status_label = _NO_RESPONSE if status is None else str(status)
    _current.keitaro_requests.labels(method, path_template, status_label).inc()
    _current.keitaro_duration.labels(method, path_template).observe(duration_seconds)


def inc_push(result: PushMetricResult) -> None:
    """Учесть исход публикации."""
    _check_result(result, get_args(PushMetricResult))
    _current.push.labels(result).inc()


def inc_create(result: CreateMetricResult) -> None:
    """Учесть исход создания кампании."""
    _check_result(result, get_args(CreateMetricResult))
    _current.create.labels(result).inc()


def inc_frontend_errors(n: int) -> None:
    """Учесть принятые ошибки фронта."""
    _current.frontend_errors.inc(n)
