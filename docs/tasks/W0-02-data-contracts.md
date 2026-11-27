# W0-02 Данные: конфиг, часы, модели, миграция, запросы, ошибки

| | |
|---|---|
| Статус | in_progress |
| Волна | 0 (после W0-01) |
| Сложность | L (исполнитель Sonnet или оркестратор; ревью gpt-6.2-sol) |
| Требования PRD | контракт для всех; DEV-1 (профили) |
| Задачи техплана | T1.2, T1.3 (схема) |

## Контекст

Фундамент данных, на который опираются все сервисы. Здесь всё **реализуется полностью** (это не заглушки): конфиг с профилями, внедряемые часы, тип даты, ORM-модели всех таблиц, миграция, общие запросы, доменные ошибки, список стран. Слой БД делается в рабочем минимуме (одна сессия, обычные транзакции) с итоговыми сигнатурами — полноценные движки сделает W1-01.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/00-conventions.md` — «Переменные окружения»
- `docs/implementation/02-data-model.md` (целиком)
- `docs/implementation/03-backend-api.md` — таблица кодов ошибок

## Цель

Миграция `0001_initial` создаёт схему точно по документу; конфиг, часы, запросы и ошибки готовы и покрыты тестами.

## Владеет

```owned
backend/app/config.py
backend/app/clock.py
backend/app/db.py
backend/app/db_types.py
backend/app/models.py
backend/app/errors.py
backend/app/queries.py
backend/app/countries.py
backend/alembic.ini
backend/alembic/**
backend/tests/unit/test_config.py
backend/tests/unit/test_clock.py
backend/tests/integration/test_schema.py
backend/tests/integration/test_queries.py
backend/tests/unit/test_errors.py
backend/tests/__init__.py
backend/tests/unit/__init__.py
backend/tests/integration/__init__.py
```

- `backend/app/config.py`, `backend/app/clock.py`, `backend/app/db.py`, `backend/app/db_types.py`, `backend/app/models.py`
- `backend/app/errors.py`, `backend/app/queries.py`, `backend/app/countries.py`
- `backend/alembic.ini`, `backend/alembic/**`
- `backend/tests/unit/test_config.py`, `backend/tests/unit/test_clock.py`, `backend/tests/integration/test_schema.py`, `backend/tests/integration/test_queries.py`, `backend/tests/unit/test_errors.py`

## Контракт

- `app.config`: `Settings` (все переменные из `00-conventions.md`, вычисляемые `db_path`, `log_dir`, `allowed_origins`, `secret_values`), `get_settings()` с кэшем и `override_settings()` для тестов.
- `app.clock`: `now() -> datetime` (aware UTC) и `set_clock(fn)` / `reset_clock()` — **все сервисы берут время только отсюда**, тесты управляют временем.
- `app.db`: `init_db(settings)`, `dispose_db()`, `read_session()`, `write_tx()`, `check_meta(settings)` — сигнатуры итоговые.
- `app.db_types.UTCDateTime`.
- `app.models`: классы `Meta`, `Offer`, `Campaign`, `Stream`, `StreamOffer`, `StreamPush`, `StreamEvent`, `OperationLog`, `ErrorEvent`.
- `app.errors`: `DomainError(code, http_status, detail, context=None, errors=None)`; по фабрике на каждый код таблицы `03-backend-api.md` (например `push_conflict()`, `stream_readonly(reason)`, `offer_rejected(offer_id)`); `LockBusy`.
- `app.queries` (реализованы, async, принимают `AsyncSession`): `load_campaign(s, id)`, `load_stream(s, id)`, `load_streams(s, campaign_id)`, `load_bindings(s, stream_id)` (по `sort_order`), `find_pending(s, stream_id)`, `latest_push_error(s, stream_id)`, `offers_by_ids(s, ids)`, `get_meta(s, key)`, `set_meta(s, key, value)`.
- `app.countries`: `COUNTRIES: dict[str, str]` (249 кодов ISO 3166-1 alpha-2 → русское название), `is_valid_country(code)`.

## План

- [x] 1. `config.py` (профили, URL по умолчанию, ключ ≥ 8, `allowed_origins` от `APP_PORT`, `secret_values`), `clock.py`.
- [x] 2. `db_types.UTCDateTime`, `models.py` со всеми колонками, `NOT NULL`, именованными CHECK, индексами, частичным `ux_pushes_pending` (`sqlite_where`).
- [x] 3. Alembic (async `env.py`, `render_as_batch=True`, URL из `Settings`), миграция `0001_initial`.
- [x] 4. `db.py` — рабочий минимум с итоговыми сигнатурами.
- [x] 5. `errors.py`, `queries.py`, `countries.py`.
- [x] 6. Тесты, `verify`.

- [x] 7. **Доработка по ревью оркестратора (Codex sol):**
  - `error_events`: именованные CHECK на длину в **байтах** — `ck_error_events_message_len`: `length(CAST(message AS BLOB)) <= 4096`, `ck_error_events_stack_len`: `stack IS NULL OR length(CAST(stack AS BLOB)) <= 4096` — в модели и в `0001_initial`; тест: 4097 байт → IntegrityError, 4096 — ок, `stack=NULL` — ок.
  - `stream_offers` (и прочие таблицы с ожидаемым AUTOINCREMENT): `sqlite_autoincrement=True` в `__table_args__`; индекс `stream_events (stream_id, id DESC)` объявлен через `sa.text("id DESC")` / `desc()`, чтобы batch-пересоздание его сохраняло; расширить batch-тест: после пересоздания таблиц через `batch_alter_table` (пустая операция с `recreate="always"`) — удалённый `id` не переиспользуется, индекс сохраняет `DESC` (`PRAGMA index_xinfo`), `ux_pushes_pending` на месте.
  - `alembic/env.py`: `render_item`, который рендерит `UTCDateTime` как `sa.String(length=27)`; тест: `alembic.autogenerate.render._repr_type` (или `render_item` напрямую) для колонки `UTCDateTime` даёт `sa.String(length=27)`.
  - Тест порядка `load_bindings`: вставить строки в обратном порядке `sort_order` **и** с `id` в ином порядке так, чтобы без `ORDER BY` порядок отличался (или сравнить с запросом без сортировки).

## Тесты

- `tests/unit/test_config.py`: `fake` без URL → `http://localhost:8090/admin_api/v1`; `emulator` без URL → URL эмулятора; ключ из 5 символов → ошибка с понятным текстом; `APP_PORT=9090` → `http://127.0.0.1:9090` в `allowed_origins`; `secret_values` содержит ключ и непустой DSN; разные профили → разные `db_path`.
- `tests/unit/test_clock.py`: `now()` aware UTC; `set_clock` подменяет; `reset_clock` возвращает.
- `tests/integration/test_schema.py`: `upgrade → downgrade → upgrade`; список таблиц и колонок (имя, NOT NULL) совпадает со словарём, выписанным из `02-data-model.md`; CHECK: `share=101`, `status='removed' + pinned`, `status=NULL`, `base_status='none' + base_share=10` → IntegrityError; две `confirmed` одного потока — ок, вторая `pending` — IntegrityError; `UTCDateTime`: наивная → ValueError, `+03:00` читается как тот же момент в UTC, длина строки 27.
- `tests/integration/test_queries.py`: каждая функция на заранее вставленных строках (вставка напрямую через ORM); `load_bindings` возвращает по `sort_order`; `find_pending` — только `pending`; `latest_push_error` — последняя `failed`/`conflict` после последней `confirmed`, иначе `None`.
- `tests/unit/test_errors.py`: каждая фабрика даёт ожидаемые `code` и `http_status`; коды совпадают с таблицей документа (параметризовано).

## verify

```bash verify
(cd backend && uv run pytest tests/unit/test_config.py tests/unit/test_clock.py tests/integration/test_schema.py tests/integration/test_queries.py tests/unit/test_errors.py -q)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Ни один модуль не вызывает `datetime.now()`/`utcnow()` напрямую — только `app.clock.now()`.
- [x] Все CHECK и индексы именованы; статусы, доли, флаги и FK — `NOT NULL`.
- [ ] [оркестратор] Ревью диффа `gpt-6.2-sol` проведено, замечания закрыты.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункт 1 — `config.py`, `clock.py`, тесты (`override_settings(settings)` — контекстный менеджер, `.env` модуль сам не читает); дальше пункт 2.
- итерация 1: пункты 2–3 — типы, модели, Alembic и `0001_initial`, `test_schema.py` (добавлен CHECK `ck_operation_log_kind`; связи только child→parent с `lazy="raise"`; `db.py` и `queries.py` уже в коммите, их импортирует env.py); дальше тесты и пункты 4–5.
- итерация 1: пункты 4–6 — `db.py`, `queries.py`, `errors.py`, `countries.py` и тесты; `verify` проходит (156 тестов); для следующих задач: `init_db`/`dispose_db`/`check_meta` — async, `PUSH_SETTLE_SECONDS` < 3 × таймаут отклоняется конфигом, программным миграциям нельзя давать соединение с `foreign_keys=ON`; `make types` в Makefile всё ещё заглушка «появится в W0-02», но в эту задачу не входит; дальше — ревью оркестратора.
- итерация 1: пункт 7 — CHECK на байты в `error_events`, перенос `AUTOINCREMENT` (со счётчиком) и `DESC` через batch в `env.py`, `render_item`, тесты (в том числе порядка `load_bindings`); исправлен нестабильный batch-тест (Alembic переставляет `UNIQUE`, служебные индексы теперь сверяются по колонкам); `verify` проходит (163 теста); дальше — повторное ревью оркестратора.
