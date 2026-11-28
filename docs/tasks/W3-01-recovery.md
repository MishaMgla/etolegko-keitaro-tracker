# W3-01 Восстановление публикации

| | |
|---|---|
| Статус | in_progress |
| Волна | 3 |
| Сложность | L (ревью gpt-6.2-sol обязательно) |
| Требования PRD | ED-10, ED-17 (одно событие push) |
| Задачи техплана | T4.2 (восстановление) |

## Контекст

Если PUT завершился неоднозначно (таймаут, обрыв, 5xx после отправки) или процесс упал посреди публикации, неизвестно, применилось ли изменение. Восстановление выясняет это по текущему состоянию Keitaro и правилу settle: повтор **того же** снимка не раньше `PUSH_SETTLE_SECONDS`, правки до этого заблокированы. Решения — чистая функция `decide_recovery` (W1-08), подтверждение — `publisher.confirm` (W2-05).

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/plan/features.md` — «Push», шаг 9 «Восстановление» и таблица исходов
- `docs/implementation/05-editor-engine.md` — `recover` и `recheck`
- `backend/app/services/{recovery,publisher,push_decision}.py`, `backend/app/locks.py`, тестовый стенд (фикстуры fake in-process)

## Цель

`recover(push_id)`, `recheck(stream_id)` и `resolve_from_list(...)` реализованы; все ветки восстановления, включая позднее применение и падение после PUT, проверены на fake in-process.

## Владеет

```owned
backend/app/services/recovery.py
backend/tests/integration/test_recovery.py
backend/tests/integration/test_recovery_crash.py
```

- `backend/app/services/recovery.py`
- `backend/tests/integration/test_recovery.py`, `backend/tests/integration/test_recovery_crash.py`

## Контракт

Сигнатуры из W0-03: `async recover(push_id) -> PushResult` (под уже взятой блокировкой кампании), `async recheck(stream_id) -> PushResult` (сам берёт блокировку), `async resend(push_id) -> PushResult` (повтор того же снимка, под блокировкой), `async resolve_from_list(session, stream, raw: RawStream, push) -> ResolveOutcome` — решение по уже полученным данным **внутри транзакции Fetch**: `confirm`/`finish` вызываются с `session=` (без второй `write_tx`), при `resend` повтор выполняет Fetch после своей транзакции (W4-01). Успех восстановления → `PushResult.status = "recovered"`.

## План

- [x] 1. `recover`: `ambiguous_at` для брошенной; `get_stream` (404 → поток удалён, `failed` `stream_deleted`; ошибка → `outcome_unknown=True`, 409 `push_outcome_unknown`); `check_raw` → проблемы → `conflict` + флаг потока + 409 `stream_readonly`; `decide_recovery` → `confirm` / `settling` (409 `push_settling` с `retry_after_seconds`) / `resend` (повтор PUT того же снимка, `put_count += 1`; неоднозначная ошибка повтора → новый `ambiguous_at`) / `conflict`.
- [x] 2. `recheck`: блокировка кампании → `find_pending` (нет → 409 `nothing_to_recheck`) → `recover`.
- [x] 3. `resolve_from_list`: то же решение без GET, без PUT внутри транзакции.
- [ ] 4. Тесты, `verify`.
- [ ] 90. **Доработка по ревью оркестратора (Codex sol).** Это уточняет правила восстановления и имеет приоритет над псевдокодом в `docs/implementation/05-editor-engine.md` (документы обновит оркестратор):
  - **время начала чтения**: `recover` берёт `read_started_at = clock.now()` **до** `get_stream`; `resolve_from_list(session, stream, raw, push, *, read_started_at: datetime)` получает его обязательным аргументом;
  - **до дедлайна** (`read_started_at < ambiguous_at + push_settle_seconds`) при корректном сыром ответе разрешён только `confirm`, и только если `put_count <= 1` и K == снимок; всё остальное (K == база, чужое состояние, K == снимок при `put_count > 1`) → `settling` без записи статуса и без PUT. С дедлайна — обычный `decide_recovery` с `now=read_started_at`. Проблемы сырого ответа и 404 — как раньше, сразу;
  - **отметка повтора**: `resend` до PUT в одной `write_tx` (только `status='pending'`) делает `put_count += 1` и `ambiguous_at = clock.now()`, чтобы после падения процесса посреди повтора ожидание считалось от последней отправки;
  - `recheck` добавляет `push.id` в `campaign_locks.in_flight_pushes` на время восстановления (снимает в `finally`);
  - тесты: GET начат до дедлайна, а ответ получен после (часы сдвигаются, пока ответ задержан) → `settling`, PUT нет; перезапуск после начала повтора (старый `ambiguous_at` заменён) → `settling`, PUT нет; чужое состояние до дедлайна → `pending` и `settling`, после дедлайна → `conflict`; `put_count=2` и K == снимок до дедлайна → `settling`, после → `confirmed` без PUT; в тестах исходов `stream_deleted`/`stream_readonly`/`push_conflict` проверяются HTTP-статус и `context`; прежние тесты приведены к новым правилам.

## Тесты

`tests/integration/test_recovery.py` (fake in-process через `FaultInjectingTransport` из W0-04 — клиентские сбои без реального ожидания, `clock` для settle; `forwarded_count` считает реальные PUT):
- `timeout_before` → Push → recheck до settle → 409 `push_settling` с `retry_after_seconds`; `clock.advance(31)` → recheck → повтор того же снимка: `stream_pushes.put_count=2` (попытки клиента), `forwarded_count(PUT)=1` (дошёл до fake один), `confirmed`, в fake — снимок;
- `delayed_apply` → `release_delayed()` до истечения settle (запоздавший PUT применился) → `clock.advance(31)` → recheck → K == снимок → `confirmed` без повтора (`forwarded_count(PUT) == 1`);
- `timeout_after_apply` → recover сразу видит K == снимок → `confirmed`;
- `status_500_after_apply` → `confirmed`;
- `close_after_apply` → recover видит K == снимок → `confirmed`; `timeout_before` + `clock.advance(31)` → повтор → `confirmed`;
- GET в recover недоступен (сбой fake на GET) → `outcome_unknown=True`, 409; любое действие редактора → 409 `push_in_progress`; после снятия сбоя recheck → `confirmed`;
- recover видит 404 → поток `deleted_in_keitaro`, `failed` `stream_deleted`, событий `push` 0;
- recover видит дубли / `state="weird"` / `schema="redirect"` → `conflict`, `readonly_reason`, событий `push` 0;
- K ≠ база и ≠ снимок → `conflict`, 409 `push_conflict`;
- после любого успешного восстановления — ровно одно событие `push` и одна запись `confirmed`;
- `resolve_from_list`: K == снимок → `confirmed` в той же транзакции; K == база и settle истёк → результат «нужен повтор»; до settle → «проверяется».

`tests/integration/test_recovery_crash.py`:
- **падение после применённого PUT до T2**: Push через fake; `monkeypatch` подменяет `publisher.confirm` функцией, бросающей исключение один раз (эмуляция падения процесса после успешного PUT, подтверждение не записано); создаётся **новый** экземпляр приложения на той же БД с тем же fake → `stream_view.push.outcome_unknown == True` → `clock.advance(31)` → recheck → `confirmed`; за весь сценарий `put_count == 1`, одна `confirmed`, одно событие `push`.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_recovery.py tests/integration/test_recovery_crash.py -q)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app tests)
```

## Критерии приёмки

- [ ] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [ ] Повтор отправляет **ровно** сохранённый снимок, никогда не текущий черновик.
- [ ] До истечения settle повтор невозможен; правки заблокированы, пока `pending`.
- [ ] [оркестратор] Ревью диффа `gpt-6.2-sol` проведено (обязательный дебат по ветке «поздний PUT»).

## Блокеры

_(пусто)_

## Журнал

итерация 1: добавлена основа восстановления и тест ожидания повтора; дальше — завершить сценарии fake in-process и запустить verify

итерация 2: добавлены проверки удаления, конфликтов и недоступного GET; дальше — fake in-process, тест падения и verify (отдельный pytest зависает при подготовке SQLite)

итерация 3: усилена проверка повтора снимка и исправлена типизация теста; дальше — fake in-process, тест падения и verify (pytest зависает при подготовке SQLite)

итерация 4: добавлена проверка повторного неоднозначного PUT и нового settle; дальше — fake in-process, тест падения и verify (pytest зависает при подготовке SQLite)

итерация 5: добавлена проверка подтверждения применённого снимка без ожидания и повторного PUT; дальше — fake in-process, тест падения и verify (pytest зависает при открытии SQLite)

итерация 6: усилена проверка повторной отправки сохранённого снимка и retry_after; дальше — fake in-process, тест падения и verify (pytest зависает при создании SQLite; ruff и mypy проходят)

итерация 7: добавлена проверка блокировки правок после недоступного GET; дальше — fake in-process, тест падения и verify (pytest зависает, файл теста падения ещё не создан; ruff и mypy проходят)

итерация 8: добавлены сценарии четырёх сбоев PUT на fake in-process; дальше — проверить их выполнение, тест падения и остальные сценарии (pytest зависает при подготовке SQLite; ruff и mypy проходят)

итерация 9: добавлены сценарии падения после PUT и resolve_from_list; дальше — проверить pytest и оставшиеся сценарии (SQLite зависает при подготовке, ruff и mypy проходят)

итерация 10: добавлены сценарии 500 после PUT и восстановления после сбоя GET; дальше — запустить pytest и verify в окружении раннера (SQLite зависает при подготовке)

итерация 1: уточнены границы settle и учёт повтора, добавлены тесты; дальше — выполнить интеграционные тесты и завершить проверку сценариев

итерация 2: добавлена проверка recheck до settle на fake; дальше — выполнить интеграционные тесты и verify (aiosqlite зависает даже вне pytest в песочнице; ruff и mypy проходят)

итерация 3: добавлена проверка чужого состояния после первой отправки до и после settle; дальше — выполнить интеграционные тесты и verify (pytest зависает в окружении; сбор 23 тестов, ruff и mypy проходят)

итерация 4: добавлена проверка in_flight при ошибке recheck; дальше — выполнить интеграционные тесты и verify (pytest зависает в окружении; сбор 24 тестов, ruff и mypy проходят)

итерация 5: добавлены проверки settle при повторе через resolve_from_list; дальше — выполнить интеграционные тесты и verify (pytest зависает в окружении; сбор 26 тестов, ruff и mypy проходят)

итерация 6: добавлена проверка recheck без pending; дальше — выполнить интеграционные тесты и verify (aiosqlite зависает в окружении, ruff и mypy проходят)
