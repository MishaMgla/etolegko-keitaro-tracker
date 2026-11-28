# W2-06 Health, статус, запись ошибок

| | |
|---|---|
| Статус | in_progress |
| Волна | 2 |
| Сложность | M |
| Требования PRD | OBS-5, OBS-6, OBS-9 (API) |
| Задачи техплана | T1.9, T5.5 (бэкенд) |

## Контекст

Проверки живости и готовности, сводка состояния системы для UI и журнал ошибок `error_events`, в который пишут обработчики ошибок бэкенда (W1-03) и приём ошибок фронта (W2-07). Ни один из этих эндпоинтов не вызывает Keitaro.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/07-observability.md` — «Health»
- `docs/implementation/03-backend-api.md` — «Система»
- `docs/implementation/02-data-model.md` — `error_events`, `meta`
- `backend/app/services/system.py`, `backend/app/api/{health,system}.py`, тестовый стенд

## Цель

`/health`, `/health/ready`, `/api/system/status`, `/api/system/errors` работают; `record_error` и очистка старых записей реализованы.

## Владеет

```owned
backend/app/services/system.py
backend/app/api/health.py
backend/app/api/system.py
backend/tests/integration/test_system.py
backend/tests/api/test_system_api.py
```

- `backend/app/services/system.py`, `backend/app/api/health.py`, `backend/app/api/system.py`
- `backend/tests/integration/test_system.py`, `backend/tests/api/test_system_api.py`

## Контракт

Сигнатуры из W0-03: `record_error(source, level, message, *, stack=None, request_id=None, path=None, user_agent=None, context=None, count=1)`, `status()`, `list_errors(source, request_id, cursor, limit)`, `purge_old_errors()`, `start_retention_task(app)`.

## План

- [x] 1. `record_error`: санитайзер, обрезка до 4 КБ, fingerprint, своя короткая `write_tx`; при ошибке БД — только лог (не бросает).
- [x] 2. `/health` без БД; `/health/ready` — `SELECT 1` + ревизия Alembic == head (503 иначе), `last_keitaro_call` из `meta`.
- [x] 3. `status()` — версия, профиль, URL Keitaro, БД, ревизия, последний вызов Keitaro, `errors_24h` по источникам (по `created_at`).
- [x] 4. `list_errors` — фильтры на сервере, курсор; `purge_old_errors` (старше 7 дней); фоновая задача раз в час + при старте.
- [x] 5. Тесты, `verify`.

## Тесты

`tests/integration/test_system.py`:
- `record_error` пишет строку с `request_id`; секрет в `message` вырезан; сообщение 10 КБ обрезано до 4 КБ; сбой БД (инъекция) → не бросает, событие в логе;
- `errors_24h` точен при 1200 записях (часть старше суток через `clock`);
- `purge_old_errors` удаляет старше 7 дней и оставляет свежие;
- `list_errors(request_id=…)` находит ровно свои записи; курсор отдаёт все без пропусков.

`tests/api/test_system_api.py`:
- `/health` → 200 без обращения к БД (БД закрыта в тесте);
- `/health/ready` → 200; после ручной смены `alembic_version` на старую → 503;
- `/api/system/status` — поля по схеме;
- `/health`, `/health/ready`, `/api/system/*` → ноль вызовов Keitaro (`keitaro_mock.calls == []`, OBS-6).

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_system.py tests/api/test_system_api.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [ ] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] `record_error` никогда не бросает исключение наружу.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункт 1 — `record_error` (санитайзер до обрезки, 4 КБ в байтах; у backend-стека остаётся конец, у frontend — начало; контекст приводится к годному JSON); дальше пункт 2.
- итерация 1: пункт 2 — `/health/ready` (`system.readiness()`; нет `alembic_version` → `outdated`, база не читается → `unavailable`/`unknown`); дальше пункт 3.
- итерация 1: пункт 3 — `status()` и `/api/system/status` (`errors_24h` — число записей, а не сумма `count`; при недоступной БД 200 с `db=unavailable` и нулями; версия из `pyproject.toml`); дальше пункт 4.
- итерация 1: пункт 4 — `list_errors` и `/api/system/errors` (курсор по `id`), `purge_old_errors`, фоновая очистка при старте и раз в час; дальше пункт 5.
- итерация 1: пункт 5 — `verify` зелёный (70 тестов задачи), весь набор бэкенда 1068 тестов проходит; план выполнен.
- итерация 2: Ruff и mypy проходят, pytest зависает при подготовке первой фикстуры БД; дальше повторить verify в рабочем окружении.
- итерация 3: Ruff и mypy проходят, pytest снова зависает на фикстуре БД; минимальный пример aiosqlite тоже зависает; дальше повторить verify в рабочем окружении.
- итерация 4: Ruff и mypy проходят, pytest и минимальный запрос aiosqlite зависают до таймаута; дальше повторить verify в рабочем окружении.
- итерация 5: pytest не завершил подготовку стенда и остановлен при снижении доступной памяти ниже 1500 МБ; дальше повторить verify при достаточной памяти.
- итерация 6: Ruff и mypy проходят, pytest не вывел результатов за 120 секунд и остановлен по таймауту; дальше повторить verify в рабочем окружении.
- итерация 7: Ruff и mypy проходят, pytest снова остановлен по таймауту 120 секунд без результатов; дальше повторить verify в рабочем окружении.
- итерация 8: verify не запущен: доступно менее 1500 МБ памяти, swap заполнен; дальше повторить verify при достаточной памяти.
- итерация 9: pytest остановлен при снижении доступной памяти ниже 1500 МБ, Ruff проходит; дальше повторить verify при достаточной памяти.
- итерация 10: verify не запущен: после ожидания доступно 906 МБ памяти, swap заполнен; дальше повторить verify при достаточной памяти.
