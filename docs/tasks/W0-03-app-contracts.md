# W0-03 Приложение и сервисы: схемы API, роутеры-заглушки, точка сборки, сигнатуры

| | |
|---|---|
| Статус | todo |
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

**Точка сборки `main.py`** — `create_app(settings=None) -> FastAPI`, lifespan вызывает по порядку: `logging.configure_logging`, `sentry.init_sentry`, `db.init_db` + `db.check_meta`, создание `KeitaroClient` (в `app.state.keitaro`), `observability.install`, `metrics.install`, `catalog.warmup_in_background`, `system.start_retention_task`; при `E2E_MODE` — подключение роутера `testing`; при остановке — отмена задач, закрытие клиента, `db.dispose_db`. Все эти функции существуют в своих модулях (заглушки ничего не делают и не падают).

**Роутеры** — по файлу на группу, все пути и методы из `03-backend-api.md`, `response_model`, `responses` с кодами ошибок; тело — `raise not_implemented()` (501, `code="not_implemented"`), кроме `GET /health` (уже рабочий).

**Сервисы и чистые функции** — сигнатуры дословно из `05-editor-engine.md`, в частности:
- `merge.parse_remote(raw: RawStream) -> tuple[list[RemoteOffer], list[str]]`, `merge.merge(local, remote, offer_names, normalize_pending: bool) -> MergeResult`;
- `push_decision.check_raw(raw: RawStream) -> list[str]`, `decide_before_put(remote, base, snapshot) -> Literal["proceed","already_applied","conflict"]`, `decide_recovery(remote, base, snapshot, ambiguous_at, now, settle_seconds) -> Literal["confirm","resend","settling","conflict"]`;
- `locks.CampaignLocks`: `async try_acquire(id)`, `async acquire_wait(id, timeout)`, `release(id)`, `in_flight_pushes: set[int]`; синглтон `locks.campaign_locks`;
- `editor.*` возвращают `EditorResult(stream_id: int, notices: list[Notice])` — сборку `StreamView` делает слой API через `views.stream_view(...)`;
- `publisher.push(...)`, `publisher.confirm(...)`, `publisher.finish(...)`; `recovery.recover(push_id)`, `recovery.recheck(stream_id)`, `recovery.resolve_from_list(session, stream, raw, push)`;
- `system.record_error(source, level, message, *, stack=None, request_id=None, path=None, context=None)`;
- `metrics.install(app)`, `metrics.observe_keitaro_call(...)`, `metrics.inc_push(result)`, `metrics.inc_create(result)`, `metrics.inc_frontend_errors(n)`.

**Генерация типов** — `scripts/gen_types.sh`: импортирует `create_app` (без запуска сервера), выгружает `app.openapi()` в JSON, запускает `npx openapi-typescript` с фиксированной версией из `frontend/package.json` → `frontend/src/api/schema.d.ts`.

## План

- [ ] 1. `api/schemas.py` — все модели запросов и ответов, `ErrorResponse`.
- [ ] 2. Роутеры-заглушки, `deps.py` (доступ к клиенту, настройкам, request_id).
- [ ] 3. `keitaro/` — схемы ответов по фикстурам, иерархия ошибок (с `may_have_applied`), класс клиента с сигнатурами.
- [ ] 4. `services/*`, `locks.py`, `logging.py`, `observability.py`, `metrics.py`, `sentry.py` — сигнатуры, dataclass, заглушки.
- [ ] 5. `main.py` со всеми хуками.
- [ ] 6. `scripts/gen_types.sh`, `make types`, `schema.d.ts`, джоба CI `types` (`make types && git diff --exit-code frontend/src/api/schema.d.ts`).
- [ ] 7. Тесты, `verify`.

## Тесты

`backend/tests/test_app_contracts.py`:
- `test_app_starts_with_all_hooks` — lifespan вызывает каждый хук ровно один раз (подмена `monkeypatch` и счётчики), `/health` → 200.
- `test_openapi_has_all_endpoints` — каждый путь и метод из таблиц `03-backend-api.md` (список в тесте) есть в `app.openapi()`.
- `test_stub_endpoints_return_501` — параметризовано по всем эндпоинтам, кроме `/health`, с разрешённым `Origin`: 501, тело по `ErrorResponse`, `code == "not_implemented"`.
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

- [ ] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит целиком (повторная генерация типов не даёт диффа).
- [ ] Изменены только файлы из «Владеет».
- [ ] Каждая сигнатура из `05-editor-engine.md` и `04-keitaro-client-and-fake.md` существует с указанными именами, аргументами и типами.
- [ ] Точка сборки подключает все хуки; ни одной задаче следующих волн не нужно менять `main.py`.
- [ ] Ревью диффа `gpt-6.2-sol` проведено оркестратором, замечания закрыты.

## Блокеры

_(пусто)_

## Журнал

_(пусто)_
