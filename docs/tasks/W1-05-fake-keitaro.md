# W1-05 Fake Keitaro

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | M |
| Требования PRD | DEV-1 |
| Задачи техплана | T1.7 |

## Контекст

Отдельный сервис, который ведёт себя как эмулятор Keitaro в объёме, нужном обёртке, и умеет управляемые сбои. На нём идут разработка, интеграционные тесты публикации и e2e — без нагрузки на настоящий эмулятор.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/04-keitaro-client-and-fake.md` — раздел «Fake Keitaro» целиком
- `docs/keitaro-api/payloads.md`, `docs/keitaro-api/fixtures/README.md`

## Цель

`fake_keitaro` отвечает на все эндпоинты, которые использует обёртка, как эмулятор; режимы сбоев и управляющие эндпоинты работают; есть Dockerfile.

## Владеет

```owned
fake_keitaro/fake_keitaro/**
fake_keitaro/seed/**
fake_keitaro/tests/**
fake_keitaro/Dockerfile
```

- `fake_keitaro/fake_keitaro/**`, `fake_keitaro/seed/**`, `fake_keitaro/tests/**`, `fake_keitaro/Dockerfile` (манифест и lock-файл — W0-01, новых зависимостей не добавлять)

## Контракт

- Приложение: `fake_keitaro.app:create_app(seed_dir: Path | None = None, control_enabled: bool | None = None) -> FastAPI` — используется in-process в тестах бэкенда (W2-05, W2-11) через `ASGITransport`.
- Данные сида: `fake_keitaro/seed/*.json` — копия `docs/keitaro-api/fixtures/{offers,groups,domains,traffic_sources}.json`.
- Управление (`/__fake__/*`, только при `FAKE_CONTROL_ENABLED=true` или `control_enabled=True`): `reset`, `seed {"scenario":"video"}`, `faults` (POST/DELETE), `calls`, `state`.
- Режимы сбоев: `timeout_before`, `timeout_after_apply`, `delayed_apply` (`apply_after_seconds`), `close_connection`, `status_500`, `status_502`, `status_500_after_apply`, `status_406_offer`; поля `method`, `path` (glob), `times`, `delay_seconds`.

## План

- [x] 1. Состояние в памяти, сид из `seed/`, счётчики ID (кампании с 1000, потоки с 5000, привязки с 9000), журнал вызовов.
- [x] 2. `/admin_api/v1`: campaigns (GET list/one, POST, DELETE), streams (POST, GET, PUT), `campaigns/{id}/streams`, offers, groups, domains, traffic_sources; Api-Key; форматы как в фикстурах; правила PUT (замена списка, сохранение `id` привязки, 406 на неизвестный оффер и `state`, без проверки суммы).
- [x] 3. Управляющие эндпоинты и сценарный сид `video` (кампания «Video demo», поток Flow 1 redirect AU→google, Flow 2 landings с тремя офферами 34/33/33).
- [x] 4. Режимы сбоев (задержки — `asyncio.sleep`; `close_connection` — закрытие транспорта без ответа).
- [x] 5. `Dockerfile` (uvicorn, порт 8090, непривилегированный пользователь).
- [x] 6. Тесты, `verify`.

## Тесты

`fake_keitaro/tests/`:
- `test_auth` — без `Api-Key` → 401 `{"error":"Unauthorized"}`.
- `test_create_campaign_shape` — ключи ответа ⊇ ключей `campaign_create_response.json`, `alias` — 8 hex, `domain` и `group` заполнены.
- `test_streams_shapes` — ответы создания потоков совпадают по ключам с фикстурами flow1/flow2.
- `test_put_replaces_list_keeps_binding_id` — [18001, 18002] → PUT [18001, 18003] → 18002 нет, `id` привязки 18001 тот же.
- `test_put_unknown_offer_406`, `test_put_unknown_state_406` — тексты ошибок как в `fixtures/errors.json`.
- `test_put_disabled_kept` — `disabled` с долей сохраняется.
- `test_put_sum_not_validated` — 50+40 → 200.
- `test_delete_campaign_then_404` — потоки → 404 «Campaign not found».
- `test_fault_timeout_before` — ответ дольше заданного, состояние не изменилось.
- `test_fault_timeout_after_apply` / `test_fault_500_after_apply` — состояние изменилось, ответ задержан / 500.
- `test_fault_delayed_apply` — ответ задержан, состояние меняется через `apply_after_seconds` (проверка через `/__fake__/state` до и после).
- `test_fault_close_connection` — клиент получает `RemoteProtocolError`, состояние не изменилось.
- `test_fault_406_offer` — 406 с ID первого оффера из тела.
- `test_fault_times` — `times: 1` → срабатывает один раз.
- `test_control_disabled` — без флага `/__fake__/*` → 404.
- `test_reset_and_seed_video` — после `seed video` кампания с потоками как описано; `reset` очищает.
- `test_calls_journal` — каждый вызов API записан (метод, путь, статус).

Задержки в тестах — 0.2–0.5 с (параметр `delay_seconds`), не реальные 15 с. Режимы с задержкой и `close_connection` проверяются на **настоящем HTTP**: fake поднимается uvicorn в фоновом потоке на `127.0.0.1` со случайным портом (pytest-socket разрешает localhost), клиент — `httpx.AsyncClient` с коротким таймаутом. Серверные режимы нужны для e2e; интеграционные тесты бэкенда используют клиентские сбои `FaultInjectingTransport` (W0-04).

## verify

```bash verify
(cd fake_keitaro && uv run pytest -q)
(cd fake_keitaro && uv run ruff check . && uv run mypy fake_keitaro)
```

```bash verify-orchestrator
docker build -q -t fake-keitaro-test fake_keitaro
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит; `verify-orchestrator` (сборка образа) проходит при приёмке.
- [x] Изменены только файлы из «Владеет», новых зависимостей нет.
- [x] Формы ответов совпадают с фикстурами эмулятора по ключам и вложенным полям.
- [x] `create_app()` можно поднять in-process без сети и без файлов вне пакета.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункт 1 — `seed/` (копия фикстур), `seed.py`, `state.py` (счётчики, журнал вызовов), `create_app(seed_dir, control_enabled)`; дальше — Admin API.
- итерация 1: пункт 2 — `/admin_api/v1` (кампании, потоки, справочники), `Api-Key`, правила PUT, тесты форм по фикстурам; дальше — управление и сид `video`.
- итерация 1: пункт 3 — `/__fake__/{ping,reset,seed,calls,state}` только при включённом управлении (`ping` тоже, smoke-тест обновлён), сценарий `video`; `faults` — вместе с режимами сбоев; дальше — сбои.
- итерация 1: пункт 4 — 8 режимов сбоев и `/__fake__/faults` (по умолчанию `times` 1, задержки 15 с; ответ после задержки без применения — 504), отложенное применение отменяют `reset` и остановка; задержки и обрыв проверены на настоящем uvicorn; дальше — Dockerfile.
- итерация 1: пункт 5 — `Dockerfile` (uid 10001, порт 8090, HEALTHCHECK по TCP: `ping` без `FAKE_CONTROL_ENABLED` отвечает 404), образ локально собран, контейнер проверен и удалён; дальше — финальная проверка.
- итерация 1: пункт 6 — все тесты из «Тесты» есть, `verify` проходит (113 тестов), тесты и mypy бэкенда с новым fake проходят (374), изменены только файлы из «Владеет», зависимости не менялись; дальше — ревью.
