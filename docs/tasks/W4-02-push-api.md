# W4-02 API публикации и проверки

| | |
|---|---|
| Статус | in_progress |
| Волна | 4 |
| Сложность | M |
| Требования PRD | ED-9, ED-10, ED-14, ED-15, ED-16, OBS-8 (push) |
| Задачи техплана | T4.5 (бэкенд) |

## Контекст

HTTP-слой над публикацией (W2-05) и восстановлением (W3-01): `POST /api/streams/{id}/push` и `POST /api/streams/{id}/push/recheck`, коды ошибок по контракту, метрики исходов.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/03-backend-api.md` — «Потоки (редактор)», коды 409/422/502, правила отображения
- `backend/app/api/streams.py`, `backend/app/services/{publisher,recovery,views}.py`, `backend/app/metrics.py`, тестовый стенд

## Цель

Оба эндпоинта работают на fake in-process, ответы и коды — по контракту, `editor_push_total` растёт с правильной меткой.

## Владеет

```owned
backend/app/api/streams.py
backend/tests/api/test_push_api.py
```

- правки `backend/app/api/streams.py` (только обработчики `push` и `push/recheck`)
- `backend/tests/api/test_push_api.py`

## План

- [x] 1. `push` → `publisher.push(stream_id, confirm_empty)` → `StreamMutationResult`; `recheck` → `recovery.recheck`.
- [x] 2. Метрики: `inc_push` для `ok`, `conflict`, `failed`, `recovered` (подтверждено через восстановление), `outcome_unknown`.
- [ ] 3. Тесты, `verify`.

## Тесты

`tests/api/test_push_api.py` (fake in-process):
- успех → 200, поток белый, `editor_push_total{result="ok"}` вырос;
- конфликт (поток изменён в fake напрямую) → 409 `push_conflict`, метрика `result="conflict"`;
- пустой без `confirm_empty` → 422 `empty_push_not_confirmed`; с ним → 200;
- сумма 90 → 422 `invalid_share_sum`;
- дубли / удалённый поток → 409 `stream_readonly`;
- 406 (fake `status_406_offer`) → 409 `offer_rejected` с `context.offer_id`; следующий GET карточки содержит `last_push_error.offer_id`;
- `timeout_before` → 409 `push_settling` с `retry_after_seconds`; recheck до settle → 409 `push_settling`; после `clock.advance` → 200, поток белый, метрика `editor_push_total{result="recovered"}` выросла (в HTTP-ответе отдельного поля нет — `StreamMutationResult` не меняется);
- GET в recover недоступен → 409 `push_outcome_unknown`, метрика `result="outcome_unknown"`;
- recheck без `pending` → 409 `nothing_to_recheck`;
- POST без Origin → 403.
- во время Push (ответ PUT задержан барьером через `FaultInjectingTransport`/событие) `POST .../offers` того же потока → 409 `push_in_progress`, другого потока → 200; ни одного `database is locked`.

## verify

```bash verify
(cd backend && uv run pytest tests/api/test_push_api.py tests/api/test_streams_api.py -q)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app tests)
```

## Критерии приёмки

- [ ] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [ ] Коды ошибок совпадают с `03-backend-api.md`.

## Блокеры

_(пусто)_

## Журнал

итерация 1: подключены push и recheck, добавлен тест восстановления; дальше метрики и остальные тесты, pytest завис в песочнице.

итерация 2: добавлены метрики исходов push и recheck и проверки метрик; pytest завис и завершён по timeout; дальше остальные API-тесты и verify.

итерация 3: добавлены API-тесты публикации, проверены ruff и mypy; pytest завис в песочнице, дальше verify у раннера.
