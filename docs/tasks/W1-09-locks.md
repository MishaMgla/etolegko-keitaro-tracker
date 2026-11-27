# W1-09 Блокировки кампаний

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | S |
| Требования PRD | ED-9, ED-4 (сериализация Fetch/Push) |
| Задачи техплана | T4.2 (часть) |

## Контекст

Fetch, Push и Create одной кампании не должны выполняться одновременно. Бэкенд работает в одном процессе, поэтому достаточно `asyncio.Lock` на кампанию: занятая блокировка для Fetch/Push — немедленный отказ, для Create — ожидание с таймаутом.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/05-editor-engine.md` — «Транзакции и блокировки»
- `backend/app/locks.py`, `backend/app/errors.py` (`LockBusy`)

## Цель

`CampaignLocks` работает по контракту: немедленный отказ без точки переключения между проверкой и захватом, ожидание с таймаутом, освобождение, учёт выполняющихся публикаций.

## Владеет

```owned
backend/app/locks.py
backend/tests/unit/test_locks.py
```

- `backend/app/locks.py`
- `backend/tests/unit/test_locks.py`

## Контракт

Не меняются: `CampaignLocks.try_acquire(id)` (async, `LockBusy` при занятости), `acquire_wait(id, timeout)` (async, `LockBusy` по таймауту), `release(id)`, `in_flight_pushes: set[int]`, синглтон `campaign_locks`.

## План

- [x] 1. Реализация по описанию в `05-editor-engine.md`.
- [x] 2. Контекстные менеджеры `holding(id)` (try) и `holding_wait(id, timeout)` для удобства сервисов — добавить, не меняя существующих сигнатур.
- [x] 3. Тесты, `verify`.

## Тесты

`tests/unit/test_locks.py`:
- свободный → `try_acquire` успешен; второй `try_acquire` того же ID → `LockBusy`; другой ID — успешен;
- после `release` снова свободен;
- `acquire_wait` ждёт освобождения (вторая задача получает блокировку после `release` первой);
- `acquire_wait` с таймаутом 0.1 при удержании → `LockBusy`;
- 100 параллельных `try_acquire` одного ID → ровно один успех;
- `holding` освобождает при исключении внутри блока;
- `in_flight_pushes` — добавление и удаление.

## verify

```bash verify
(cd backend && uv run pytest tests/unit/test_locks.py -q --cov=app.locks --cov-fail-under=100)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит, покрытие = 100%.
- [x] Изменены только файлы из «Владеет».

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункт 1 — `try_acquire`, `acquire_wait`, `release` и тесты; отступление от псевдокода `05-editor-engine.md`: занятость — это `locked()` **или** есть ожидающие (иначе сразу после `release` `try_acquire` встаёт в очередь); дальше — пункт 2.
- итерация 1: пункт 2 — `holding` и `holding_wait` (отдают замок, освобождают при исключении и отмене) и тесты; дальше — пункт 3.
- итерация 1: пункт 3 — `verify` проходит (28 тестов, покрытие `app.locks` 100%), весь бэкенд — 402 passed; изменены только файлы из «Владеет» и файл задачи; задача готова.
