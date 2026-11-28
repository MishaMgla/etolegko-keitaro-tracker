# W3-04 API действий редактора и истории

| | |
|---|---|
| Статус | in_progress |
| Волна | 3 |
| Сложность | M |
| Требования PRD | ED-5..8, ED-11, ED-17 (HTTP), NFR-7 |
| Задачи техплана | T3.3 |

## Контекст

HTTP-слой над локальными действиями редактора (W2-04): каждое действие возвращает `StreamMutationResult` — обновлённый поток (через `views.stream_view`) и уведомления. Эндпоинты публикации и проверки добавит W4-02.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/03-backend-api.md` — «Потоки (редактор)», коды ошибок
- `backend/app/api/streams.py`, `backend/app/services/{editor,views}.py`, тестовый стенд

## Цель

Эндпоинты add/remove/restore/pin/unpin/normalize/cancel и events работают и отдают ошибки по контракту.

## Владеет

```owned
backend/app/api/streams.py
backend/tests/api/test_streams_api.py
```

- `backend/app/api/streams.py` (кроме обработчиков `push` и `push/recheck` — они остаются заглушками до W4-02)
- `backend/tests/api/test_streams_api.py`

## План

- [x] 1. Обработчики действий → сервис → `views.stream_view` в `read_session` → `StreamMutationResult`.
- [x] 2. `GET /api/streams/{id}/events` с курсором.
- [x] 3. Тесты, `verify`.

## Тесты

`tests/api/test_streams_api.py`:
- Add в поток 34/33/33 → 200, в ответе 4 строки по 25, `dirty=true`, `changes_count=1`;
- каждый код ошибки: `offer_already_bound`, `not_offer_stream`, `offer_not_in_catalog`, `offer_not_active`, `stream_readonly`, `push_in_progress` — статус и `code` по контракту, `request_id` в теле;
- notice SH-3 (все закреплены) в ответе Add;
- Cancel → поток белый;
- events: пагинация, порядок;
- POST без Origin → 403; несуществующий поток → 404 `stream_not_found`;

## verify

```bash verify
(cd backend && uv run pytest tests/api/test_streams_api.py -q)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app tests)
```

## Критерии приёмки

- [ ] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет»; обработчики публикации не тронуты.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: реализованы действия, история и тесты; далее проверить pytest и verify (потоки окружения зависают).
- итерация 2: проверены покрытие, границы изменений, ruff и mypy; pytest зависает при инициализации aiosqlite даже вне тестов, далее verify у раннера.
- итерация 3: исправлена фикстура каталога и добавлена проверка ответа restore; ruff и mypy прошли, pytest снова завис в окружении, далее verify у раннера.

- итерация 4: ruff и mypy прошли, pytest завис до тайм-аута; далее verify у раннера.
