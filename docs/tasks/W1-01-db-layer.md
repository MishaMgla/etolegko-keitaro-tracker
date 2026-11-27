# W1-01 Слой БД

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | M |
| Требования PRD | NFR-6, NFR-9 (одна база на процесс), DEV-1 (изоляция профилей) |
| Задачи техплана | T1.3 |

## Контекст

SQLite допускает одного писателя на всю базу. Чтобы HTTP-вызовы к Keitaro никогда не держали транзакцию, нужны два движка (чтение — `BEGIN`, запись — `BEGIN IMMEDIATE`) и короткие сессии. В волне 0 (W0-02) сделан рабочий минимум с итоговыми сигнатурами; здесь — полноценная реализация без изменения сигнатур.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/02-data-model.md` — разделы «Подключение», «Типы», таблица `meta`
- `backend/app/db.py`, `backend/app/db_types.py` (контракт волны 0)

## Цель

`read_session()` и `write_tx()` работают по рецепту SQLAlchemy для SQLite; транзакции не остаются открытыми; параллельные записи не падают с `database is locked`; файл БД привязан к источнику Keitaro.

## Владеет

```owned
backend/app/db.py
backend/app/db_types.py
backend/tests/integration/test_db.py
backend/tests/integration/test_migrations.py
```

- `backend/app/db.py`, `backend/app/db_types.py`
- `backend/tests/integration/test_db.py`, `backend/tests/integration/test_migrations.py`

## Контракт

Сигнатуры из волны 0 не меняются: `read_session() -> AsyncContextManager[AsyncSession]`, `write_tx() -> AsyncContextManager[AsyncSession]`, `init_db(settings)`, `dispose_db()`, `check_meta(settings)`.

## План

- [x] 1. Два движка на `sqlite+aiosqlite:///{db_path}`: `isolation_level=None` у драйвера, событие `connect` — PRAGMA (`journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`, `synchronous=NORMAL`); событие `begin` — `BEGIN` у read-движка, `BEGIN IMMEDIATE` у write-движка.
- [x] 2. `read_session()` / `write_tx()` — новая `AsyncSession` на вход, commit/rollback и close на выход.
- [x] 3. `check_meta(settings)`: первый старт пишет `keitaro_base_url` и `profile`; несовпадение → `RuntimeError` с текстом «Файл БД принадлежит другому источнику Keitaro: <url>».
- [x] 4. `UTCDateTime`: фиксированный формат `YYYY-MM-DDTHH:MM:SS.ffffffZ`, нормализация `astimezone(UTC)`, `ValueError` на наивных.
- [x] 5. Тесты, `verify`.

## Тесты

`tests/integration/test_db.py`:
- `test_pragmas` — в новом соединении `journal_mode=wal`, `foreign_keys=1`, `busy_timeout=5000`.
- `test_read_does_not_block_write` — открыта `read_session` с выполненным SELECT; параллельно `write_tx` делает INSERT и коммитит без ожидания > 1 с.
- `test_write_begins_immediate` — внутри `write_tx` вторая `write_tx` в другой задаче ждёт и выполняется после первой (порядок фиксируется списком), без `database is locked`.
- `test_no_open_transaction_after_exit` — после выхода из обоих хелперов у соединений пула `in_transaction()` = False.
- `test_rollback_on_exception` — исключение внутри `write_tx` → изменения не сохранены.
- `test_concurrent_writes_20` — 20 задач по одному INSERT через `write_tx` → все 20 строк, ни одной ошибки.
- `test_check_meta_first_start_and_mismatch` — первый вызов пишет meta; второй с другим URL → RuntimeError с URL в тексте.
- `test_profiles_isolated` — профили `fake` и `emulator` создают разные файлы; кампания с **одинаковым ID 1000, но разными именами** записана в каждый — каждый профиль видит только свою.
- `test_utc_datetime_format` — значение в БД имеет длину 27 и сортируется лексикографически как время.

`tests/integration/test_migrations.py`:
- `test_upgrade_downgrade_upgrade` и `test_pending_index_survives_batch` — после `upgrade head` частичный индекс `ux_pushes_pending` существует (`PRAGMA index_list`), вторая `pending` → IntegrityError.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_db.py tests/integration/test_migrations.py tests/integration/test_schema.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет»; сигнатуры `app/db.py` не изменились (`tests/integration/test_schema.py` и `tests/test_app_contracts.py` зелёные).
- [x] В коде нет `assert` для проверки входных данных.
- [x] Ни одна транзакция не открывается вне хелперов.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: сделал пункты 1–5 (два движка, `read_session`/`write_tx`, `check_meta`, тесты; `UTCDateTime` из волны 0 уже соответствует пункту 4 — только покрыт тестами), `verify`, mypy по тестам и все 392 теста бэкенда зелёные; дальше — ревью.
