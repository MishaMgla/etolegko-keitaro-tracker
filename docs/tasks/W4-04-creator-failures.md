# W4-04 Создаватор: отказы и гонки

| | |
|---|---|
| Статус | in_progress |
| Волна | 4 |
| Сложность | M |
| Требования PRD | CR-4, CR-6 |
| Задачи техплана | T2.2 (гонки) |

## Контекст

Создаватор (W3-02) проверен на основных отказах. Здесь — гонки с карточкой и Fetch и сбои самого отката, которые трудно воспроизвести, не имея всех частей системы вместе.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/05-editor-engine.md` — `services/creator.py`, блокировки
- `backend/app/services/{creator,sync}.py`, `backend/app/locks.py`, тестовый стенд (барьеры)

## Цель

Гонки и отказы отката дают определённые и задокументированные исходы.

## Владеет

```owned
backend/tests/integration/test_creator_failures.py
backend/app/services/creator.py
```

- `backend/tests/integration/test_creator_failures.py`
- исправления `backend/app/services/creator.py`, если тесты выявят ошибку (каждое исправление — отдельный коммит с объяснением)

## Тесты

`tests/integration/test_creator_failures.py` (respx + барьеры):
- **карточка раньше Create**: ответ `create_campaign` задержан; в это время `open_campaign(id)` берёт блокировку и импортирует кампанию без потоков; Create дожидается блокировки, создаёт потоки и сохраняет итог; итог в БД — два потока, `created_via_wrapper=True`;
- то же, но Flow 2 падает → DELETE в Keitaro, локальных строк кампании нет;
- **сбой отката**: Flow 2 падает, DELETE тоже падает → 502 с `context.rolled_back=false`, `campaign_id`, `step`; запись `operation_log(kind="rollback", ok=False)`; метрика `rollback_failed`;
- **БД недоступна при записи журнала отката** (инъекция) → событие в stdout с `request_id`, ответ всё равно 502 с `context`;
- `acquire_wait` по таймауту (блокировку держит долгий Fetch) → откат и 502 с понятным `detail`.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_creator_failures.py tests/integration/test_creator.py -q)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app tests)
```

## Критерии приёмки

- [ ] Все тесты из «Тесты» существуют и проходят, прежние тесты создаватора не сломаны.
- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».

## Блокеры

_(пусто)_

## Журнал

итерация 1: добавлены тесты гонок и отказов отката, Ruff и mypy прошли; pytest завис в песочнице, далее verify у раннера.

итерация 2: исправлены ответы DELETE в тестовых моках по контракту Keitaro; далее verify у раннера.

итерация 3: исправлены проверки контекста, инъекция сбоя записи и request ID; Ruff и mypy прошли, pytest завис до timeout 120, далее verify у раннера.
