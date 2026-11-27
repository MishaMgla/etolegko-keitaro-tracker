# W0-03 Приложение и сервисы: схемы API, роутеры-заглушки, точка сборки, сигнатуры

| | |
|---|---|
| Статус | in_progress |
| Волна | 0 (после W0-02) |
| Сложность | L (исполнитель Sonnet или оркестратор; ревью gpt-6.2-sol) |
| Требования PRD | контракт для всех |
| Задачи техплана | каркасы T1.4–T1.9, T2–T5 |

## Контекст

После этой задачи 30+ задач пойдут параллельно против **этого контракта**. Здесь фиксируется всё, что видно снаружи модулей: Pydantic-схемы API, роутеры со всеми путями (ответ 501), точка сборки `main.py` со **всеми** хуками жизненного цикла, клиент Keitaro и его ошибки (сигнатуры), сервисы и чистые функции (dataclass + сигнатуры, тела `raise NotImplementedError`), модули-заглушки. Генерируются TS-типы.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/03-backend-api.md` (целиком)
- `docs/implementation/04-keitaro-client-and-fake.md` — «KeitaroClient», «Payload'ы», «Ошибки»
- `docs/implementation/05-editor-engine.md` (все сигнатуры и dataclass)
- `docs/implementation/07-observability.md` — список хуков (что подключается при старте)
- `docs/keitaro-api/fixtures/*.json` (для схем ответов Keitaro)

## Цель

Приложение стартует со всеми хуками-заглушками; OpenAPI содержит все эндпоинты с итоговыми схемами; все сигнатуры существуют и проходят mypy strict; `schema.d.ts` сгенерирован и проверяется в CI.

## Владеет

```owned
backend/app/api/**
backend/app/main.py
backend/app/keitaro/**
backend/app/services/**
backend/app/locks.py
backend/app/logging.py
backend/app/observability.py
backend/app/metrics.py
backend/app/sentry.py
scripts/gen_types.sh
frontend/src/api/schema.d.ts
Makefile
.github/workflows/ci.yml
backend/tests/test_app_contracts.py
```

- `backend/app/api/**` (схемы `schemas.py`, `deps.py`, роутеры `catalog.py`, `campaigns.py`, `creator.py`, `streams.py`, `system.py`, `health.py`, `client_logs.py`, `testing.py`)
- `backend/app/main.py`
- `backend/app/keitaro/**`
- `backend/app/services/**` (`shares`, `merge`, `snapshot`, `push_decision`, `catalog`, `views`, `sync`, `editor`, `publisher`, `recovery`, `creator`, `system`, `client_logs`)
- `backend/app/locks.py`, `backend/app/logging.py`, `backend/app/observability.py`, `backend/app/metrics.py`, `backend/app/sentry.py`
- `scripts/gen_types.sh`, `frontend/src/api/schema.d.ts`, цель `types` в `Makefile`, джоба `types` в `.github/workflows/ci.yml`
- `backend/tests/test_app_contracts.py`

## Контракт

**Точка сборки `main.py`** — `create_app(settings=None) -> FastAPI`:
- **при сборке приложения** (middleware и роутеры нельзя добавлять из lifespan): `logging.configure_logging`, `sentry.init_sentry`, `observability.install` (middleware и обработчики ошибок), `metrics.install`, подключение всех роутеров; при `E2E_MODE` — роутер `testing`;
- **в lifespan** (ресурсы): `db.init_db` + `db.check_meta`, создание `KeitaroClient` (в `app.state.keitaro`), `catalog.warmup_in_background`, `system.start_retention_task`; при остановке — отмена задач, закрытие клиента, `db.dispose_db`.

Все эти функции существуют в своих модулях. `logging.configure_logging`, `logging.get_logger` и `logging.sanitize` — **рабочий минимум** (structlog в stdout, console/json, маскирование по ключам), чтобы задачи волны 1 не зависели от W1-02; полную реализацию (санитайзер по значению, файл, трейсбеки) делает W1-02. `observability.install` — тоже **рабочий минимум**: ASGI-middleware request_id (генерация/проверка, заголовок ответа) и обработчик `DomainError` → `ErrorResponse`; полную реализацию (access-лог, Origin, валидация, 500) делает W1-03. Остальные — заглушки, которые ничего не делают и не падают.

**Роутеры** — по файлу на группу, все пути и методы из `03-backend-api.md`, `response_model`, `responses` с кодами ошибок; заглушка помечается декоратором `@stub` из `app/api/deps.py` (регистрирует путь в `STUB_ENDPOINTS` и отвечает 501 `code="not_implemented"`). Реализуя эндпоинт, задача просто убирает декоратор — постоянный тест проверяет 501 только для зарегистрированных заглушек и не требует правок.

**Сервисы и чистые функции** — сигнатуры дословно из `05-editor-engine.md`, в частности:
- `merge.parse_remote(raw: RawStream) -> tuple[list[RemoteOffer], list[str]]`, `merge.merge(local, remote, offer_names, normalize_pending: bool) -> MergeResult`;
- `push_decision.check_raw(raw: RawStream) -> list[str]`, `decide_before_put(remote, base, snapshot) -> Literal["proceed","already_applied","conflict"]`, `decide_recovery(remote, base, snapshot, ambiguous_at, now, settle_seconds) -> Literal["confirm","resend","settling","conflict"]`;
- `locks.CampaignLocks`: `async try_acquire(id)`, `async acquire_wait(id, timeout)`, `release(id)`, `in_flight_pushes: set[int]`; синглтон `locks.campaign_locks`;
- `editor.*` возвращают `EditorResult(stream_id: int, notices: list[Notice])` — сборку `StreamView` делает слой API через `views.stream_view(...)`;
- `publisher.push(...)`, `publisher.confirm(...)`, `publisher.finish(...)`; `recovery.recover(push_id)`, `recovery.recheck(stream_id)`, `recovery.resolve_from_list(session, stream, raw, push)`;
- `system.record_error(source, level, message, *, stack=None, request_id=None, path=None, user_agent=None, context=None, count=1)`;
- `publisher.confirm(push_id, *, session=None)`, `publisher.finish(push_id, status, code, *, session=None, offer_id=None, flag_stream=None, mark_stream_deleted=False)`; `PushResult(stream_id, status: Literal["confirmed","recovered","noop"], notices)`;
- `recovery.resend(push_id)`, `ResolveOutcome = Literal["confirmed","failed","conflict","settling","resend"]`; `sync.apply_remote_streams(...) -> ApplyResult(notices, resend_push_ids)`;
- `keitaro.schemas.KStream` с сырыми `offers: list[dict]` и `to_raw() -> RawStream`; наблюдатель клиента `on_call(method, path_template, status, duration_ms, error)`;
- `metrics.install(app)`, `metrics.observe_keitaro_call(...)`, `metrics.inc_push(result)`, `metrics.inc_create(result)`, `metrics.inc_frontend_errors(n)`.

**Клиент Keitaro** — конструктор `KeitaroClient(base_url, api_key, timeout, *, transport: httpx.AsyncBaseTransport | None = None, on_call=None)`: `transport` — точка инъекции для тестов (ASGI-fake и `FaultInjectingTransport`), `create_app` берёт его из `app.state.keitaro_transport`, если тест его задал.

**Генерация типов** — `scripts/gen_types.sh`: импортирует `create_app` (без запуска сервера), выгружает `app.openapi()` в JSON, запускает `npx openapi-typescript` с фиксированной версией из `frontend/package.json` → `frontend/src/api/schema.d.ts`.

## План

- [x] 1. `api/schemas.py` — все модели запросов и ответов, `ErrorResponse`.
- [x] 2. Роутеры-заглушки, `deps.py` (доступ к клиенту, настройкам, request_id).
- [x] 3. `keitaro/` — схемы ответов по фикстурам, иерархия ошибок (с `may_have_applied`), класс клиента с сигнатурами.
- [x] 4. `services/*`, `locks.py`, `logging.py`, `observability.py`, `metrics.py`, `sentry.py` — сигнатуры, dataclass, заглушки.
- [x] 5. `main.py` со всеми хуками.
- [x] 6. `scripts/gen_types.sh`, `make types`, `schema.d.ts`, джоба CI `types` (`make types && git diff --exit-code frontend/src/api/schema.d.ts`).
- [x] 7. Тесты, `verify`.

## Тесты

`backend/tests/test_app_contracts.py`:
- `test_app_starts_with_all_hooks` — `create_app()` вызывает хуки сборки (`configure_logging`, `init_sentry`, `observability.install`, `metrics.install`) ровно один раз, lifespan — хуки ресурсов (`init_db`, `check_meta`, клиент, `warmup_in_background`, `start_retention_task`) ровно один раз (подмена `monkeypatch` и счётчики); `/health` → 200.
- `test_openapi_has_all_endpoints` — каждый путь и метод из таблиц `03-backend-api.md` (список в тесте) есть в `app.openapi()`.
- `test_stub_endpoints_return_501` — параметризовано по `STUB_ENDPOINTS` (на момент W0 — все, кроме `/health`) с разрешённым `Origin`: 501, тело по `ErrorResponse`, `code == "not_implemented"`. Тест остаётся зелёным по мере реализации эндпоинтов.
- `test_middleware_installed_at_build` — `create_app()` без lifespan уже содержит middleware request_id (ответ на `/health` имеет `X-Request-ID`).
- `test_minimal_logging_works` — `get_logger().info("x", api_key="s")` → в stdout строка с `***`.
- `test_signatures_exist` — для списка (модуль, имя) из `05-editor-engine.md` объект существует и вызываем; для async-функций `inspect.iscoroutinefunction`.
- `test_testing_router_only_in_e2e_mode` — без `E2E_MODE` пути `/api/__test__/*` нет в OpenAPI.
- `test_keitaro_schemas_parse_fixtures` — схемы ответов разбирают каждую фикстуру из `docs/keitaro-api/fixtures/` без ошибок.

## verify

```bash verify
(cd backend && uv run pytest tests/test_app_contracts.py -q)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app)
make types
git diff --exit-code frontend/src/api/schema.d.ts
(cd frontend && npx tsc --noEmit)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком (повторная генерация типов не даёт диффа).
- [x] Изменены только файлы из «Владеет».
- [x] Каждая сигнатура из `05-editor-engine.md` и `04-keitaro-client-and-fake.md` существует с указанными именами, аргументами и типами.
- [x] Точка сборки подключает все хуки; ни одной задаче следующих волн не нужно менять `main.py`.
- [ ] [оркестратор] Ревью диффа `gpt-6.2-sol` проведено, замечания закрыты.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункты 1–7 готовы, `verify` проходит. Решения для следующих задач: атрибут `schema_` (JSON `schema`) в `KStream`, `KStreamCreate`, `StreamView`; сервисы берут клиента из `keitaro.provider.get_client()`, настройки — из `get_settings()` (lifespan подменяет их настройками приложения); `create_app()` собирается без API-ключа, запуск без него падает; заглушка `/metrics` живёт в `metrics.install` (заменяет W2-08); сигнатуры, которых нет в документах (`catalog`, `system`, `client_logs`, `creator.create`, `sync.list_campaigns`, `apply_remote_streams`, типы `push_decision`, `session` у `views`), выбраны здесь, часть имён сверена grep'ом по соседним файлам задач (отступление от правила «только документы из списка»); дальше — ревью оркестратора.
