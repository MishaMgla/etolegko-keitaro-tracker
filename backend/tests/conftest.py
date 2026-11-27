"""Общий тестовый стенд бэкенда: фикстуры для всех тестов.

Рядом: `factories.py` (строки БД), `keitaro_mock.py` (мок Keitaro и формы ответов), `helpers.py` (часы,
сбои транспорта, гонки, логи, запуск приложения). Сеть закрыта pytest-socket (`pyproject.toml`).

Маркеры:
- `needs_fake` — тесту нужно поведение fake Keitaro (`/admin_api/v1`), которое появляется в W1-05;
- `catalog_warmup` — не отключать фоновый прогрев каталога при запуске приложения фикстурами.
"""

import asyncio
import inspect
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from asgi_lifespan import LifespanManager
from fake_keitaro.app import create_app as create_fake_app
from fastapi import FastAPI
from pydantic import SecretStr

from alembic import command
from app import clock as app_clock
from app import db as database
from app.config import Settings, override_settings
from app.main import create_app
from app.services import catalog as catalog_service
from tests.helpers import (
    FaultInjectingTransport,
    ManualClock,
    api_client,
    isolated_global_state,
    started_app,
)
from tests.keitaro_mock import KeitaroMock

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_API_KEY = "test-key-12345"
KEITARO_TEST_BASE_URL = "http://keitaro.test/admin_api/v1"
MIGRATION = "0001_initial"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "needs_fake: нужен fake Keitaro с /admin_api/v1 (W1-05)")
    config.addinivalue_line("markers", "catalog_warmup: не отключать прогрев каталога при запуске приложения")


@pytest.fixture(autouse=True)
def isolate_global_state() -> Iterator[None]:
    """Включена для всех тестов: сбрасывает глобальное состояние процесса (`isolated_global_state`).

    По умолчанию каждый тест начинается с пустым `campaign_locks`, несчитанным кэшем `get_settings()` и
    ненастроенным structlog; настройку логов, сделанную тестом, следующий тест не видит. structlog
    настраивает `create_app()` (фикстуры `app`, `unstarted_app`) или явный `configure_logging`.
    """
    with isolated_global_state():
        yield


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """Настройки теста; на время теста их же возвращает `get_settings()`.

    По умолчанию: `DATA_DIR=tmp_path`, профиль `fake`, ключ `test-key-12345`,
    `KEITARO_BASE_URL=http://keitaro.test/admin_api/v1`, `PUSH_SETTLE_SECONDS=30`,
    `LOG_FILE_ENABLED=false`; остальное — значения по умолчанию из `app.config` (переменные окружения
    настроек удаляются, чтобы тест от них не зависел). Разрешённый Origin — `http://localhost:8080`.
    Другие значения: переопределение этой фикстуры через `settings.model_copy(update={...})` — их получают
    `db` и `app`; `get_settings()` вне миграции и lifespan вернёт их только внутри `override_settings`.
    """
    for name, field in Settings.model_fields.items():
        monkeypatch.delenv(name.upper(), raising=False)
        if isinstance(field.validation_alias, str):
            monkeypatch.delenv(field.validation_alias, raising=False)
    prepared = Settings(
        keitaro_profile="fake",
        keitaro_api_key=SecretStr(TEST_API_KEY),
        keitaro_base_url=KEITARO_TEST_BASE_URL,
        push_settle_seconds=30,
        data_dir=tmp_path,
        log_file_enabled=False,
    )
    with override_settings(prepared):
        yield prepared


@pytest.fixture(name="db")
async def db_fixture(settings: Settings) -> AsyncIterator[Path]:
    """Файловая SQLite с миграцией `0001_initial` и открытым `app.db`; значение — путь к файлу.

    Файл — `settings.db_path` (по умолчанию внутри `tmp_path`), пустой; миграция идёт именно по настройкам
    фикстуры `settings`, даже если она переопределена. Работать через `app.db.read_session()` и
    `app.db.write_tx()`. После теста — `dispose_db()`.
    """
    await database.init_db(settings)
    try:
        # env.py Alembic берёт путь к базе из `get_settings()`.
        with override_settings(settings):
            # В отдельном потоке: env.py запускает собственный event loop.
            await asyncio.to_thread(command.upgrade, Config(BACKEND_DIR / "alembic.ini"), MIGRATION)
        yield settings.db_path
    finally:
        await database.dispose_db()


@pytest.fixture
def clock() -> Iterator[ManualClock]:
    """Управляемые часы приложения (`app.clock.now()`).

    Стоят на 2030-01-01 12:00:00 UTC; `clock.now`, `clock.advance(seconds)`, `clock.set(dt)`. После теста
    возвращаются системные часы.
    """
    manual = ManualClock()
    app_clock.set_clock(manual)
    try:
        yield manual
    finally:
        app_clock.reset_clock()


@pytest.fixture
def keitaro_mock(settings: Settings) -> Iterator[KeitaroMock]:
    """Строгий respx-мок на `settings.keitaro_base_url` (см. `KeitaroMock`).

    Маршрутов по умолчанию нет: любой запрос к Keitaro — ошибка теста. `assert_all_mocked=True`,
    `assert_all_called=False`; `keitaro_mock.calls` — список `(метод, путь)`.
    """
    mock = KeitaroMock(settings.keitaro_base_url)
    with mock.router:
        yield mock
    # Незамоканный запрос мог быть проглочен кодом приложения — тест всё равно должен упасть.
    mock.assert_no_unmocked()


def _skip_warmup(_app: FastAPI) -> None:
    """Замена прогрева каталога: ничего не запускает."""


@pytest.fixture
def unstarted_app(
    settings: Settings,
    keitaro_mock: KeitaroMock,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> FastAPI:
    """Приложение `create_app(settings)` до запуска lifespan; его же запускает фикстура `app`.

    По умолчанию Keitaro замокан фикстурой `keitaro_mock`, а фоновый прогрев каталога отключён, чтобы
    запуск не делал вызовов Keitaro (маркер `catalog_warmup` оставляет прогрев).

    Чтобы приложение ходило в fake Keitaro, переопределите эту фикстуру в своём модуле или классе::

        @pytest.fixture
        def unstarted_app(unstarted_app, fake_transport):
            use_fake_keitaro(unstarted_app, fake_transport)
            return unstarted_app
    """
    if request.node.get_closest_marker("catalog_warmup") is None:
        monkeypatch.setattr(catalog_service, "warmup_in_background", _skip_warmup)
    return create_app(settings)


@pytest.fixture(name="app")
async def app_fixture(unstarted_app: FastAPI, db: Path) -> AsyncIterator[FastAPI]:
    """Запущенное приложение: lifespan выполнен на мигрированной БД фикстуры `db`.

    Настройки — фикстура `settings`, Keitaro — `keitaro_mock` (или fake, см. `unstarted_app`).
    """
    async with started_app(unstarted_app):
        yield unstarted_app


@pytest.fixture(name="client")
async def client_fixture(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """HTTP-клиент запущенного приложения `app` (ASGI, без сети).

    `base_url=http://localhost:8080`, заголовок `Origin: http://localhost:8080` (разрешённый).
    """
    async with api_client(app) as client:
        yield client


@pytest.fixture
async def fake_keitaro_app() -> AsyncIterator[FastAPI]:
    """Свежий fake Keitaro in-process: `create_app(control_enabled=True)`, lifespan выполнен.

    Состояние своё у каждого теста. До W1-05 у fake есть только `/__fake__/ping`.
    """
    factory: Callable[..., FastAPI] = create_fake_app
    # Параметр появляется в W1-05; заглушка W0-01 аргументов не принимает.
    supports_control = "control_enabled" in inspect.signature(factory).parameters
    fake = factory(control_enabled=True) if supports_control else factory()
    async with LifespanManager(fake):
        yield fake


@pytest.fixture
def fake_transport(fake_keitaro_app: FastAPI) -> FaultInjectingTransport:
    """Транспорт в `fake_keitaro_app` с управляемыми сбоями клиента (по умолчанию сбоев нет).

    Подключается к приложению через `use_fake_keitaro` до lifespan (см. `unstarted_app`) или передаётся
    прямо в `KeitaroClient(..., transport=fake_transport)`.
    """
    return FaultInjectingTransport(httpx.ASGITransport(app=fake_keitaro_app))
