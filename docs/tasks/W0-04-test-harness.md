# W0-04 Тестовый стенд бэкенда

| | |
|---|---|
| Статус | in_progress |
| Волна | 0 (после W0-03) |
| Сложность | M |
| Требования PRD | NFR-3 |
| Задачи техплана | основа тестов всех этапов |

## Контекст

Все задачи волн 1–5 пишут тесты на общем стенде. Если каждая соберёт свой — будут расхождения и конфликты. Здесь делается один стенд: временная мигрированная БД, приложение с lifespan и разрешённым Origin, строгий мок Keitaro со счётчиком, управляемые часы, барьеры для гонок, фабрики данных, подключение fake Keitaro in-process.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/02-data-model.md` — таблицы (для фабрик)
- `docs/implementation/04-keitaro-client-and-fake.md` — «Fake Keitaro» (контракт `create_app`)
- `backend/app/config.py`, `backend/app/clock.py`, `backend/app/queries.py`, `backend/app/main.py`

## Цель

Фикстуры и хелперы готовы, документированы и проверены дымовыми тестами; любой тест следующих волн собирается из них без своей обвязки.

## Владеет

```owned
backend/tests/conftest.py
backend/tests/factories.py
backend/tests/keitaro_mock.py
backend/tests/helpers.py
backend/tests/fixtures/keitaro/**
backend/tests/test_harness.py
backend/tests/**/__init__.py
```

- `backend/tests/conftest.py`, `backend/tests/factories.py`, `backend/tests/keitaro_mock.py`, `backend/tests/helpers.py`
- `backend/tests/fixtures/keitaro/**` (копия `docs/keitaro-api/fixtures/*.json`)
- `backend/tests/test_harness.py`

## Контракт

Фикстуры `conftest.py` (у каждой — docstring: что создаёт и значения по умолчанию):
- `settings` — временный `DATA_DIR` (`tmp_path`), профиль `fake`, ключ `test-key-12345`, `KEITARO_BASE_URL=http://keitaro.test/admin_api/v1`, `PUSH_SETTLE_SECONDS=30`, `LOG_FILE_ENABLED=false`.
- `db` — `init_db` + миграция `0001_initial` на файловой SQLite; после теста — `dispose_db`.
- `clock` — управляемые часы: `clock.now`, `clock.advance(seconds)`, `clock.set(dt)`; подключены через `app.clock.set_clock`.
- `keitaro_mock` — `respx`-роутер на `KEITARO_BASE_URL` с `assert_all_mocked=True` (незамоканный запрос → ошибка теста), `assert_all_called=False`; свойство `calls` (список метод+путь).
- `app` / `client` — `create_app(settings)` с lifespan (`asgi-lifespan`), `httpx.AsyncClient(ASGITransport)` с заголовком `Origin: http://localhost:8080`.
- `fake_keitaro_app` — `fake_keitaro.app.create_app(control_enabled=True)`; `fake_transport` — `FaultInjectingTransport(httpx.ASGITransport(app=fake_keitaro_app))`; хелпер `use_fake_keitaro(app, transport)` кладёт транспорт в `app.state.keitaro_transport` до lifespan — `KeitaroClient` идёт в fake без сети. До реализации W1-05 тесты, которым нужен fake, помечаются `pytest.mark.needs_fake`.
- **`FaultInjectingTransport`** (в `helpers.py`) — сбои на стороне клиента, детерминированно и без реального ожидания (ASGI-транспорт не умеет настоящие таймауты): `add(method, path_glob, mode, times=1)`, режимы: `connect_error` (запрос не передаётся, `httpx.ConnectError`), `timeout_before` (не передаётся, `httpx.ReadTimeout`), `timeout_after_apply` (передаётся в fake, затем `ReadTimeout`), `close_after_apply` (передаётся, затем `RemoteProtocolError`), `delayed_apply` (не передаётся сразу, `ReadTimeout`; запрос откладывается и применяется вызовом `release_delayed()` из теста — «позднее применение» под управлением теста и `clock`); `forwarded_count(method, path_glob)` — для подсчёта реальных PUT.

`factories.py` (async, принимают сессию; возвращают ORM-объекты; все поля по умолчанию валидны):
- `make_offer(s, id=18001, name=..., countries=["CL"])`
- `make_campaign(s, id=1000, created_via_wrapper=False, synced=True, ...)`
- `make_stream(s, id=5000, campaign_id=1000, schema="landings", position=2, ...)`
- `make_binding(s, stream_id, offer_id, status="active", share=..., pinned=False, base_status="active", base_share=..., base_pinned=False, sort_order=None)` — `sort_order` по умолчанию следующий
- `make_pending_push(s, stream_id, snapshot=..., ambiguous_at=None)`
- `make_stream_with_offers(s, shares=[34, 33, 33], **kw)` — поток с белыми привязками

`keitaro_mock.py`:
- `campaign_payload(id, name, alias, ...)`, `stream_payload(id, campaign_id, schema, offers=[(offer_id, state, share), ...], filters=[])` — формы как в фикстурах;
- `mock_list_streams(router, campaign_id, streams)`, `mock_get_stream(router, stream)`, `mock_put_stream(router, stream_id, respond_with=...)`.

`helpers.py`:
- `Barrier(n)` — точки синхронизации для гонок (`await barrier.wait("name")`);
- `run_concurrently(*coros)` — `asyncio.gather` с таймаутом 5 с;
- `capture_logs()` — контекст, собирающий события structlog;
- `count_rows(s, Model, **filters)`.

## План

- [x] 1. Копия фикстур Keitaro.
- [x] 2. `conftest.py` — фикстуры из контракта.
- [x] 3. `factories.py`, `keitaro_mock.py`, `helpers.py`.
- [x] 4. Дымовые тесты, `verify`.

- [x] 5. **Доработка по ревью оркестратора (Codex sol):**
  - фикстура `db`: миграция использует **именно** настройки фикстуры (`override_settings(settings)` на время `upgrade` или передача URL в конфиг Alembic) — тест: вложенная фикстура с другим `data_dir` мигрирует свою БД, а не путь по умолчанию;
  - `FaultInjectingTransport.release_delayed()` сериализован (`asyncio.Lock`): отложенные запросы применяются строго в порядке поступления — тест: два отложенных PUT, параллельный `release_delayed()` ×2 → порядок применения сохранён;
  - режимы `connect_error` и `timeout_before` не читают тело запроса (буферизация только для `delayed_apply`); правило `times` тратится только при реальном срабатывании;
  - `run_concurrently(..., timeout=5)` гарантированно возвращает управление: после отмены ожидание завершения тоже ограничено, зависшие задачи называются в ошибке — тест: задача, которая в `finally` ждёт события, → `TimeoutError` с именем задачи за ≤ timeout + 1 с;
  - autouse-фикстура сбрасывает глобальное состояние между тестами: `campaign_locks` (`_locks`, `in_flight_pushes`), конфигурацию structlog/логирования, кэш `get_settings` — тест: состояние, оставленное одним тестом, не видно в следующем;
  - `test_use_fake_keitaro` проверяет реальный путь: клиент, созданный lifespan, делает запрос через транспорт, `forwarded_count` растёт.

## Тесты

`backend/tests/test_harness.py`:
- `test_db_fixture_migrated` — все таблицы существуют.
- `test_clock_controls_now` — `clock.advance(30)` → `app.clock.now()` сдвинулось на 30 с.
- `test_keitaro_mock_strict` — незамоканный запрос клиентом → тест получает ошибку respx; замоканный — проходит, `calls` содержит его.
- `test_client_has_origin` — POST от фикстуры `client` на любой изменяющий путь → статус ≠ 403 (Origin передаётся).
- `test_factories_defaults_valid` — каждая фабрика создаёт строку без нарушений CHECK; `make_stream_with_offers([34,33,33])` → три привязки, `sort_order` 0,1,2.
- `test_fake_transport_reachable` — запрос через `fake_transport` к `/__fake__/ping` (из W0-01) → 200.
- `test_fault_transport_modes` — на эхо-ASGI-приложении: `timeout_before` не доходит до приложения; `timeout_after_apply` доходит и бросает `ReadTimeout`; `delayed_apply` доходит только после `release_delayed()`; `times` ограничивает срабатывания; `forwarded_count` считает.
- `test_barrier_orders_tasks` — две задачи, барьер фиксирует порядок.
- `test_capture_logs` — событие попадает в захват.

## verify

```bash verify
(cd backend && uv run pytest tests/test_harness.py -q)
(cd backend && uv run ruff check tests && uv run mypy tests/conftest.py tests/factories.py tests/keitaro_mock.py tests/helpers.py)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Каждая фикстура и фабрика имеет docstring с описанием и значениями по умолчанию.
- [x] Стенд не обращается к сети (pytest-socket включён).

## Блокеры

_(пусто)_

## Журнал

- итерация 1: скопировал фикстуры Keitaro в `backend/tests/fixtures/keitaro/` (побайтно); дальше — `conftest.py`.
- итерация 1: `conftest.py`, `factories.py`, `keitaro_mock.py`, `helpers.py`; сверх контракта: фикстура `unstarted_app` (точка подключения fake до lifespan), прогрев каталога в ней отключён (маркер `catalog_warmup` оставляет), проглоченный незамоканный запрос роняет тест при teardown, `control_enabled=True` передаётся fake только если `create_app` его принимает (до W1-05 не принимает); дальше — дымовые тесты.
- итерация 1: `test_harness.py` (19 тестов), `verify`, `ruff`, `mypy app tests` и весь `pytest` бэкенда (362) проходят; дальше — ревью.
- итерация 1: доработка по ревью (п. 5): `db` мигрирует по настройкам фикстуры, `release_delayed` под lock, сбои без лишнего чтения тела и с тратой `times` только при срабатывании, `run_concurrently(timeout=)` (бывший `timeout_seconds`) не зависает и называет задачи, autouse `isolate_global_state`, `test_use_fake_keitaro` через клиент lifespan; `verify` и весь `pytest` бэкенда (374) проходят; дальше — ревью.
