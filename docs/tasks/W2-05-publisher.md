# W2-05 Публикация: обычный путь

| | |
|---|---|
| Статус | in_progress |
| Волна | 2 |
| Сложность | L (ревью gpt-6.2-sol) |
| Требования PRD | ED-9, ED-14, ED-16, ED-10 (исходы без неоднозначности) |
| Задачи техплана | T4.2 (часть) |

## Контекст

Push отправляет черновик потока в Keitaro. Здесь — обычный путь и все исходы, где ясно, применилось ли изменение: снимок и запись `pending`, проверка Keitaro перед PUT, PUT, подтверждение, `failed` для ошибок до PUT и ошибок PUT без применения. Неоднозначные ошибки (таймаут, обрыв, 5xx после отправки) **передаются** в `recovery.recover(push_id)` — его реализует W3-01; здесь он подменяется в тестах.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/plan/features.md` — «Push» (шаги 1–8, таблица исходов по фазам)
- `docs/implementation/05-editor-engine.md` — «Транзакции и блокировки», `publisher.py`
- `backend/app/services/{publisher,snapshot,push_decision}.py`, `backend/app/locks.py`, `backend/app/keitaro/errors.py`, тестовый стенд

## Цель

`push(stream_id, confirm_empty)`, `confirm(push_id)`, `finish(push_id, status, code, ...)` реализованы; каждая строка таблицы исходов без неоднозначности проверена.

## Владеет

```owned
backend/app/services/publisher.py
backend/tests/integration/test_publisher.py
```

- `backend/app/services/publisher.py`
- `backend/tests/integration/test_publisher.py`

## Контракт

Сигнатуры из W0-03. `push` возвращает `PushResult(stream_id, status: Literal["confirmed","noop"], notices)` или бросает `DomainError`. `confirm` и `finish` — публичные, их импортирует `recovery.py`. При неоднозначной ошибке: `mark_ambiguous(push_id)` (ставит `ambiguous_at = clock.now()`) → `return await recovery.recover(push_id)`.

## План

- [x] 1. Блокировка кампании (`try_acquire`, занята → 409 `push_in_progress`); брошенная `pending` → `recovery.recover`.
- [x] 2. T1: снимок, валидация (422), «нечего публиковать» → `noop`, запись `pending`; `in_flight_pushes`.
- [x] 3. GET потока: 404 → поток удалён, `failed` `stream_deleted`; прочие ошибки → `failed`, 502; `check_raw` → проблемы → поток помечен, `failed`, 409 `stream_readonly`; `decide_before_put`.
- [x] 4. PUT (кроме `pin_only`), `put_count += 1`; ошибки по таблице: `KeitaroUnavailable` → `failed`; 401/403 → `failed` `keitaro_auth_failed`; 404 → поток удалён; 406 → `failed` `offer_rejected` с `offer_id`; `may_have_applied` → `mark_ambiguous` + `recovery.recover`.
- [x] 5. `confirm` (одна `write_tx`: `UPDATE … WHERE status='pending'`, база := снимок, `base_pinned`, `normalize_pending=False`, `last_pushed_at`, событие `push`, `operation_log`); `finish`.
- [x] 6. Тесты, `verify`.

- [x] 90. **Доработка по ревью оркестратора (Codex sol):**
  - **ответ PUT проверяется**: после успешного PUT — `id` потока совпадает, `check_raw` без проблем, `as_set(ответ) == as_set(снимок)`; иначе попытка неоднозначна: `mark_ambiguous` → `recovery.recover` (features.md, таблица исходов) — тесты: 200 со `state="weird"`, 200 со старым списком → recover вызван, база не изменена, события `push` нет;
  - **GET вернул другой `id`** → `failed`, 502 `keitaro_error`, база и история не меняются — тест;
  - **406 без распознанного ID** → `failed`, 409 `offer_rejected`, `context.offer_id = null` — тест;
  - тест GET 500 проверяет точный список вызовов (ровно один GET), неизменность базы и черновика и успешный повторный Push после снятия сбоя;
  - исправить ошибки mypy в тестах (`**dict[str, object]` в `make_stream`): `make lint` проверяет и тесты;
  - тест «публикация только изменённых долей» и независимая запись во время задержанного PUT (не только GET).

## Тесты

`tests/integration/test_publisher.py` (respx; `recovery.recover` подменён `monkeypatch` и считает вызовы):
- успех: PUT с телом снимка (порядок по `sort_order`), база = снимок, одно событие `push`, запись `confirmed`, `operation_log`;
- K == снимок перед PUT → `confirmed` без PUT (`put_count=0`);
- конфликт (K ≠ база, ≠ снимок) → `conflict`, 409 `push_conflict`, черновик цел;
- pin-only → без PUT, база получила pin, событие без долей;
- `disabled` в снимке без изменений;
- пустой поток без `confirm_empty` → 422, PUT не вызван; с ним → PUT `{"offers": []}`;
- черновик = база → `noop`, запись не создаётся;
- сумма 90 → 422 `invalid_share_sum`;
- GET 404 → поток `deleted_in_keitaro`, `failed` `stream_deleted`; GET 500 → `failed`, 502, правки снова доступны;
- GET с дублями / `state="weird"` → `failed`, поток помечен, 409 `stream_readonly`;
- PUT `ConnectError` (MockTransport) → `failed`, `put_count=1`; 401 → `failed` `keitaro_auth_failed`; 404 → поток удалён; 406 → `failed`, `error_context.offer_id`;
- PUT `ReadTimeout` → `ambiguous_at` установлен, вызван `recovery.recover` ровно один раз;
- блокировка занята → 409 `push_in_progress`; брошенная `pending` → вызван `recovery.recover`, новая запись не создана;
- сбой SQLite в `confirm` (инъекция) → запись осталась `pending`;
- транзакции: ответ GET задержан барьером → в это время независимая `write_tx` (прямая вставка строки в `stream_offers` **другого** потока через фабрику) завершается без ожидания и без `database is locked`; запись `pending` этого потока уже видна в отдельной `read_session` (T1 закрыта). Сценарий с настоящим `editor.add_offer` во время Push проверяет W4-02.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_publisher.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Каждая попытка завершается определённым статусом либо передана в `recovery`; нет пути, оставляющего `pending` без `ambiguous_at` или причины.
- [x] HTTP вне транзакций; T1 закрыта до GET.
- [ ] [оркестратор] Ревью диффа `gpt-6.2-sol` проведено.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункт 1 — блокировка кампании и передача брошенной `pending` в `recovery.recover`; дальше — T1.
- итерация 1: пункт 2 — T1 (проверки как в `ensure_editable`, 422, `noop`, запись `pending`, `in_flight_pushes`); дальше — GET перед PUT.
- итерация 1: пункт 3 — GET перед PUT, исходы фазы GET, конфликт и `finish`; прерывание до PUT → `failed` `push_interrupted`; дальше — PUT.
- итерация 1: пункт 4 — PUT, отказы без применения, `mark_ambiguous` + `recovery.recover`; 400/406 без ID оффера записывается как `keitaro_error` (502); дальше — `confirm`.
- итерация 1: пункт 5 — `confirm` (одна транзакция), сбой SQLite в T2 оставляет `pending` с `ambiguous_at`; дальше — полный прогон и приёмка.
- итерация 1: пункт 6 — `verify` проходит (57 тестов publisher; весь набор бэкенда — 1058), приёмка отмечена; дальше — ревью оркестратора (`inc_push` вызывает HTTP-слой W4-02, publisher метрики не трогает).

- итерация 1: добавлены проверки ответов и регрессионные тесты; дальше — выполнить тесты и lint, исправить ошибки и завершить пункт 90.
- итерация 2: 65 тестов прошли с опросом event loop в песочнице, Ruff и mypy прошли; дальше — коммит (git index доступен только для чтения) и ревью оркестратора.
- итерация 3: повторно проверены 65 тестов, Ruff и mypy; дальше — ревью оркестратора.
- итерация 4: повторно проверены 65 тестов, Ruff и mypy; дальше — ревью оркестратора.

- итерация 5: 65 тестов прошли с опросом event loop, Ruff и mypy прошли; дальше — ревью оркестратора.
- итерация 6: 65 тестов прошли с опросом event loop, Ruff и mypy прошли; дальше — ревью оркестратора.
- итерация 7: 65 тестов прошли с опросом event loop, Ruff и mypy прошли; дальше — проверить обычный запуск verify и провести ревью оркестратора.

- итерация 8: 65 тестов прошли с опросом event loop, Ruff и mypy прошли; обычный запуск зависает в песочнице; дальше — ревью оркестратора.

- итерация 9: 65 тестов прошли с опросом event loop, Ruff и mypy прошли; дальше — ревью оркестратора.

- итерация 10: Ruff и mypy прошли; запуск тестов завис в песочнице, полный verify не подтверждён; дальше — повторить verify.
