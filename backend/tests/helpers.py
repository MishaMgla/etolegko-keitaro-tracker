"""Хелперы тестового стенда: часы, сбои транспорта Keitaro, гонки, логи, БД, изоляция и запуск приложения.

Фикстуры, которые всё это связывают, — в `tests/conftest.py`.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fnmatch import fnmatchcase
from typing import Any, Literal, get_args

import httpx
import structlog
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs as _structlog_capture
from structlog.typing import EventDict

from app.config import clear_settings_cache
from app.locks import campaign_locks
from app.models import Base

# Разрешённый Origin при настройках фикстуры `settings` (`APP_PORT=8080`).
ORIGIN = "http://localhost:8080"
APP_BASE_URL = "http://localhost:8080"
# Префикс API Keitaro: шаблоны путей `FaultInjectingTransport` можно писать и без него.
KEITARO_API_PREFIX = "/admin_api/v1"
CONCURRENCY_TIMEOUT_SECONDS = 5.0
# Сколько `run_concurrently` ждёт после каждой из двух отмен; вместе меньше секунды.
CANCEL_WAIT_SECONDS = 0.4
# Начальный момент управляемых часов.
CLOCK_START = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)


# --- Часы ---


class ManualClock:
    """Управляемые часы: время стоит на месте, пока тест его не сдвинет.

    Объект вызываемый, поэтому его можно передать в `app.clock.set_clock` (это делает фикстура `clock`).
    Начальный момент по умолчанию — `CLOCK_START` (2030-01-01 12:00:00 UTC).
    """

    def __init__(self, start: datetime = CLOCK_START) -> None:
        self.set(start)

    def __call__(self) -> datetime:
        return self._now

    @property
    def now(self) -> datetime:
        """Текущий момент: aware `datetime` в UTC."""
        return self._now

    def set(self, moment: datetime) -> None:
        """Переставить часы; дата без часового пояса — `ValueError`."""
        if moment.utcoffset() is None:
            raise ValueError("Часам нужна дата с часовым поясом")
        self._now = moment.astimezone(UTC)

    def advance(self, seconds: float) -> datetime:
        """Сдвинуть часы на `seconds` секунд и вернуть новый момент."""
        self._now += timedelta(seconds=seconds)
        return self._now


# --- Сбои клиента Keitaro ---

FaultMode = Literal[
    "connect_error", "timeout_before", "timeout_after_apply", "close_after_apply", "delayed_apply"
]


_FAULT_ERRORS: dict[FaultMode, tuple[type[httpx.TransportError], str]] = {
    "connect_error": (httpx.ConnectError, "соединение не установлено"),
    "timeout_before": (httpx.ReadTimeout, "таймаут до применения"),
    "timeout_after_apply": (httpx.ReadTimeout, "таймаут после применения"),
    "close_after_apply": (httpx.RemoteProtocolError, "соединение закрыто после применения"),
    "delayed_apply": (httpx.ReadTimeout, "запрос применится позже"),
}


@dataclass
class _Fault:
    method: str
    path_glob: str
    mode: FaultMode
    remaining: int


def _matches(request: httpx.Request, method: str, path_glob: str) -> bool:
    if request.method != method.upper():
        return False
    path = request.url.path
    return any(
        fnmatchcase(candidate, path_glob) for candidate in (path, path.removeprefix(KEITARO_API_PREFIX))
    )


class FaultInjectingTransport(httpx.AsyncBaseTransport):
    """Сбои на стороне клиента поверх другого транспорта (обычно ASGI-транспорта fake Keitaro).

    Всё детерминировано и без ожидания: «таймаут» — это сразу брошенное исключение httpx. Без добавленных
    сбоев запросы проходят насквозь.

    Шаблон пути — `fnmatch` (`*` захватывает и `/`) по пути запроса без query; совпадать может как полный
    путь (`/admin_api/v1/streams/5000`), так и путь без префикса API (`/streams/*`).

    Режимы:

    - `connect_error` — запрос не передаётся, `httpx.ConnectError`;
    - `timeout_before` — не передаётся, `httpx.ReadTimeout`;
    - `timeout_after_apply` — передаётся, ответ теряется, `httpx.ReadTimeout`;
    - `close_after_apply` — передаётся, ответ теряется, `httpx.RemoteProtocolError`;
    - `delayed_apply` — не передаётся сразу, `httpx.ReadTimeout`; запрос уходит дальше только при
      вызове `release_delayed()`.

    Тело запроса транспорт сам читает только для `delayed_apply`; `connect_error` и `timeout_before` его не
    трогают. Одно из `times` срабатываний тратится, только когда брошен сбой теста: если чтение тела или
    внутренний транспорт упали раньше, правило остаётся.

    Внутренний транспорт не закрывается: один экземпляр переживает перезапуск приложения.
    """

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner
        self._faults: list[_Fault] = []
        self._delayed: list[httpx.Request] = []
        self._forwarded: list[httpx.Request] = []
        self._release_lock = asyncio.Lock()

    def add(self, method: str, path_glob: str, mode: FaultMode, times: int = 1) -> None:
        """Добавить сбой для ближайших `times` подходящих запросов.

        Из нескольких подходящих сбоев раньше срабатывает добавленный раньше.
        """
        if mode not in get_args(FaultMode):
            raise ValueError(f"Неизвестный режим сбоя: {mode}")
        if times < 1:
            raise ValueError("times должен быть не меньше 1")
        self._faults.append(_Fault(method, path_glob, mode, times))

    def forwarded_count(self, method: str, path_glob: str) -> int:
        """Сколько подходящих запросов реально ушло во внутренний транспорт.

        Отложенный `delayed_apply` запрос считается только после `release_delayed()`.
        """
        return sum(_matches(request, method, path_glob) for request in self._forwarded)

    async def release_delayed(self) -> list[httpx.Response]:
        """«Позднее применение»: передать отложенные запросы и вернуть ответы на них.

        Запросы применяются по одному, строго в порядке поступления, в том числе при параллельных вызовах:
        второй вызов ждёт первый и получает только то, что тому не досталось.
        """
        responses: list[httpx.Response] = []
        async with self._release_lock:
            while self._delayed:
                responses.append(await self._apply(self._delayed.pop(0)))
        return responses

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        fault = self._take(request)
        if fault is None:
            return await self._forward(request)
        try:
            match fault.mode:
                case "delayed_apply":
                    # Отложенный запрос применяется, когда поток отправителя уже недоступен.
                    await request.aread()
                    self._delayed.append(request)
                case "timeout_after_apply" | "close_after_apply":
                    await self._apply(request)
        except BaseException:
            # Сбой теста не сработал: возвращаем занятое срабатывание.
            fault.remaining += 1
            raise
        error, message = _FAULT_ERRORS[fault.mode]
        raise error(f"Сбой теста: {message}", request=request)

    def _take(self, request: httpx.Request) -> _Fault | None:
        for fault in self._faults:
            if fault.remaining and _matches(request, fault.method, fault.path_glob):
                fault.remaining -= 1
                return fault
        return None

    async def _forward(self, request: httpx.Request) -> httpx.Response:
        self._forwarded.append(request)
        return await self._inner.handle_async_request(request)

    async def _apply(self, request: httpx.Request) -> httpx.Response:
        """Передать запрос и дочитать ответ до конца."""
        response = await self._forward(request)
        try:
            await response.aread()
        finally:
            await response.aclose()
        response.request = request
        return response


# --- Гонки ---


class Barrier:
    """Именованные точки синхронизации для `n` задач.

    `await barrier.wait("name")` возвращается, когда в точку `name` пришли все `n` участников; точки
    независимы и переиспользуются. Если участники не собрались за `timeout_seconds` (по умолчанию 5 с),
    бросается `TimeoutError` — тест не зависает.
    """

    def __init__(self, n: int, timeout_seconds: float = CONCURRENCY_TIMEOUT_SECONDS) -> None:
        if n < 1:
            raise ValueError("Участников барьера должно быть не меньше одного")
        self._parties = n
        self._timeout_seconds = timeout_seconds
        self._points: dict[str, asyncio.Barrier] = {}

    async def wait(self, name: str) -> None:
        point = self._points.get(name)
        if point is None or point.broken:
            point = self._points[name] = asyncio.Barrier(self._parties)
        async with asyncio.timeout(self._timeout_seconds):
            await point.wait()


def _start(awaitable: Awaitable[Any]) -> "asyncio.Future[Any]":
    """Запустить как задачу; задача из корутины называется именем её функции — оно попадёт в ошибку."""
    if asyncio.iscoroutine(awaitable):
        return asyncio.create_task(awaitable, name=getattr(awaitable, "__qualname__", None))
    return asyncio.ensure_future(awaitable)


def _unfinished_names(tasks: Sequence["asyncio.Future[Any]"]) -> list[str]:
    return [
        task.get_name() if isinstance(task, asyncio.Task) else repr(task) for task in tasks if not task.done()
    ]


async def _cancel_and_wait(tasks: Sequence["asyncio.Future[Any]"]) -> list[str]:
    """Отменить незавершённые задачи с ограниченным ожиданием; вернуть имена переживших первую отмену."""
    stuck: list[str] = []
    for attempt in range(2):
        pending = [task for task in tasks if not task.done()]
        if not pending:
            break
        for task in pending:
            # Повторная отмена прерывает ожидание в `finally`, чтобы задача не пережила тест.
            task.cancel()
        await asyncio.wait(pending, timeout=CANCEL_WAIT_SECONDS)
        if attempt == 0:
            stuck = _unfinished_names(tasks)
    return stuck


async def run_concurrently(
    *coros: Awaitable[Any],
    timeout: float = CONCURRENCY_TIMEOUT_SECONDS,  # noqa: ASYNC109
) -> list[Any]:
    """`asyncio.gather` с общим таймаутом (по умолчанию 5 с); результаты — в порядке аргументов.

    При ошибке одной задачи или таймауте остальные отменяются. Управление возвращается не позже чем через
    `timeout` + 1 с, даже если задача не завершается после отмены (например, ждёт в `finally`): тогда
    бросается `TimeoutError` с именами зависших задач, а ошибка другой задачи остаётся его причиной.
    Блокирующий event loop код этим не прервать.
    """
    tasks = [_start(coro) for coro in coros]
    gathered = asyncio.gather(*tasks)
    # Исход забирается всегда, иначе asyncio сообщит о непрочитанном исключении.
    gathered.add_done_callback(lambda future: future.cancelled() or future.exception())
    try:
        # `asyncio.wait` по таймауту ничего не отменяет и не ждёт отменённых — это делается ниже.
        done, _ = await asyncio.wait([gathered], timeout=timeout)
        late = [] if done else _unfinished_names(tasks)
    finally:
        stuck = await _cancel_and_wait(tasks)
    if done and not stuck:
        return list(gathered.result())
    problems = []
    if late:
        problems.append(f"не завершились за {timeout} с: {', '.join(late)}")
    if stuck:
        problems.append(f"не завершились после отмены: {', '.join(stuck)}")
    cause = gathered.exception() if done else None
    raise TimeoutError(f"Задачи {'; '.join(problems)}") from cause


# --- Логи и БД ---


@contextmanager
def capture_logs() -> Iterator[list[EventDict]]:
    """Собрать события structlog, записанные внутри блока (в stdout они не попадают).

    События проходят все настроенные процессоры, кроме последнего (рендерера): в них есть контекст запроса
    (`request_id`), `level`, `timestamp`, а секреты уже замаскированы — так же, как в настоящих логах.
    `create_app()` перенастраивает structlog, поэтому приложение создавайте до входа в блок.
    """
    # Копия до входа: structlog меняет этот список на месте.
    processors = list(structlog.get_config()["processors"])[:-1]
    with _structlog_capture(processors=processors) as events:
        yield events


async def count_rows(s: AsyncSession, model: type[Base], **filters: Any) -> int:
    """Число строк модели, у которых колонки равны значениям из `filters` (без фильтров — всех)."""
    statement = select(func.count()).select_from(model).filter_by(**filters)
    return (await s.scalar(statement)) or 0


# --- Изоляция тестов ---


@dataclass
class _LoggerState:
    level: int
    handlers: list[logging.Handler]
    filters: list[Any]
    propagate: bool
    disabled: bool


def _stdlib_loggers() -> dict[str, logging.Logger]:
    """Корневой (под именем `""`) и все созданные именованные логгеры."""
    named = {
        name: logger
        for name, logger in logging.root.manager.loggerDict.items()
        if isinstance(logger, logging.Logger)
    }
    return {"": logging.root, **named}


def _is_pytest_handler(handler: logging.Handler) -> bool:
    # pytest сам ставит и снимает свои обработчики на каждой фазе теста: их не запоминаем и не трогаем.
    return type(handler).__module__.startswith("_pytest")


def _snapshot_logging() -> dict[str, _LoggerState]:
    return {
        name: _LoggerState(
            level=logger.level,
            handlers=[handler for handler in logger.handlers if not _is_pytest_handler(handler)],
            filters=list(logger.filters),
            propagate=logger.propagate,
            disabled=logger.disabled,
        )
        for name, logger in _stdlib_loggers().items()
    }


def _restore_logging(saved: dict[str, _LoggerState]) -> None:
    """Вернуть логгеры к снимку; появившиеся после него — к настройкам нового логгера."""
    kept = {handler for state in saved.values() for handler in state.handlers}
    for name, logger in _stdlib_loggers().items():
        state = saved.get(name) or _LoggerState(logging.NOTSET, [], [], propagate=True, disabled=False)
        pytest_handlers = [handler for handler in logger.handlers if _is_pytest_handler(handler)]
        for handler in logger.handlers:
            if handler not in kept and not _is_pytest_handler(handler):
                handler.close()  # например, файл логов, открытый тестом
        logger.handlers[:] = [*state.handlers, *pytest_handlers]
        logger.filters[:] = state.filters
        logger.setLevel(state.level)  # не присваиванием: setLevel сбрасывает кэш уровней
        logger.propagate = state.propagate
        logger.disabled = state.disabled


def _reset_process_state() -> None:
    campaign_locks._locks.clear()
    campaign_locks.in_flight_pushes.clear()
    clear_settings_cache()
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()


@contextmanager
def isolated_global_state() -> Iterator[None]:
    """Не дать глобальному состоянию процесса перетекать между тестами (autouse-фикстура стенда).

    До и после блока: `campaign_locks` пуст, кэш `get_settings` сброшен, structlog — с настройками по
    умолчанию и без контекста. Логгеры stdlib после блока возвращаются к состоянию до него.
    """
    saved_logging = _snapshot_logging()
    _reset_process_state()
    try:
        yield
    finally:
        _reset_process_state()
        _restore_logging(saved_logging)


# --- Приложение ---


def use_fake_keitaro(app: FastAPI, transport: httpx.AsyncBaseTransport) -> None:
    """Направить `KeitaroClient` приложения в `transport` (обычно фикстура `fake_transport`) без сети.

    Вызывается до lifespan: клиент создаётся при запуске. С фикстурами `app`/`client` — через
    переопределение `unstarted_app` (пример — в docstring этой фикстуры).
    """
    if hasattr(app.state, "keitaro"):
        raise RuntimeError("Поздно: клиент Keitaro уже создан lifespan приложения")
    app.state.keitaro_transport = transport


@asynccontextmanager
async def started_app(app: FastAPI) -> AsyncIterator[FastAPI]:
    """Выполнить lifespan приложения вокруг блока (например, для второго экземпляра на той же БД)."""
    async with LifespanManager(app):
        yield app


@asynccontextmanager
async def api_client(app: FastAPI, *, raise_app_exceptions: bool = True) -> AsyncIterator[httpx.AsyncClient]:
    """HTTP-клиент приложения in-process с разрешённым заголовком `Origin`.

    Lifespan не запускает. `raise_app_exceptions=False` — получить ответ 500 вместо исключения приложения.
    """
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions)
    async with httpx.AsyncClient(
        transport=transport, base_url=APP_BASE_URL, headers={"Origin": ORIGIN}
    ) as client:
        yield client
