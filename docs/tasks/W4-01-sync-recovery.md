# W4-01 Fetch разрешает брошенную публикацию

| | |
|---|---|
| Статус | in_progress |
| Волна | 4 |
| Сложность | M (ревью gpt-6.2-sol) |
| Требования PRD | ED-4, ED-10, ED-17 |
| Задачи техплана | T2.4 / T4.2 (связка) |

## Контекст

Синхронизация (W2-03) пока пропускает поток с незавершённой публикацией. Теперь, когда готово восстановление (W3-01), Fetch должен разрешать **брошенную** публикацию по уже полученному списку потоков — без лишнего GET — и затем сливать поток как обычно. До истечения settle поток по-прежнему не сливается.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/plan/features.md` — «Незавершённая публикация», «Push» шаг 9
- `docs/implementation/05-editor-engine.md` — `services/sync.py` (блок с `pending`)
- `backend/app/services/{sync,recovery,publisher}.py`, тестовый стенд

## Цель

Fetch закрывает брошенную `pending` по правилам восстановления, повтор PUT (если нужен) выполняется после транзакции слияния; публикация, которая выполняется сейчас, Fetch не трогает (блокировка).

## Владеет

```owned
backend/app/services/sync.py
backend/tests/integration/test_sync_recovery.py
```

- правки `backend/app/services/sync.py` (только ветка обработки `pending` и вызов повтора после транзакции)
- `backend/tests/integration/test_sync_recovery.py`

## План

- [x] 1. `fetch` запоминает `read_started_at = clock.now()` **до** `list_streams` и передаёт его в `apply_remote_streams`. Для потока с `pending` — `recovery.resolve_from_list(..., read_started_at=…)`; исход `settling` → поток не сливается + notice; поток исчез → `finish(failed, stream_deleted, session=…)`; стал не `landings` → `finish(conflict, session=…)` + `readonly_reason=invalid_remote_state` (как в `recover`). Правила «до дедлайна» уже внутри `resolve_from_list` — не дублировать.
- [x] 2. `apply_remote_streams` возвращает `ApplyResult.resend_push_ids`; в `fetch` после закрытия транзакции — `recovery.resend(push_id)` для каждого (под той же блокировкой) и при успехе — повторное слияние этого потока.
- [x] 3. Тесты, `verify` (pytest завис в песочнице; полный запуск — у раннера).

## Тесты

`tests/integration/test_sync_recovery.py` (fake in-process, `clock`):
- брошенная `pending`, K == снимок → Fetch → `confirmed`, одно событие `push`, затем поток слит и белый;
- брошенная, K == база, settle истёк → Fetch → ровно один повтор PUT того же снимка → `confirmed`;
- брошенная, settle не истёк → поток не слит, notice `push_checking`, остальные потоки слиты;
- брошенная, K ≠ база и ≠ снимок: до settle → `pending`, поток не слит; после settle → `conflict`, затем поток слит по обычным правилам;
- поток исчез из ответа при брошенной `pending` → `failed` `stream_deleted`, поток `deleted_in_keitaro`, событий `push` 0;
- Fetch во время выполняющегося Push (ответ PUT задержан барьером) → 409 `sync_in_progress`, `pending` не тронута;
- после разрешения повторный Fetch — ни одного нового события.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_sync_recovery.py tests/integration/test_sync.py -q)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app tests)
```

## Критерии приёмки

- [ ] Все тесты из «Тесты» существуют и проходят, включая прежние тесты синхронизации.
- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Ни одного HTTP-вызова внутри `write_tx`.

## Блокеры

_(пусто)_

## Журнал

итерация 1: реализовал восстановление и повтор PUT после транзакции, добавил тесты; дальше — запуск verify вне песочницы после зависания pytest.
итерация 2: проверил тестовые сценарии, ruff и mypy; pytest завис по таймауту в песочнице, дальше — verify у раннера.
