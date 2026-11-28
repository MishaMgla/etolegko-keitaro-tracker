# W3-06 Sentry

| | |
|---|---|
| Статус | in_progress |
| Волна | 3 |
| Сложность | S |
| Требования PRD | OBS-11, OBS-4 (санитайзер в Sentry) |
| Задачи техплана | T5.6 |

## Контекст

Необязательная отправка ошибок в Sentry, если заданы `SENTRY_DSN` / `VITE_SENTRY_DSN`. Без DSN — полностью выключено. Секреты не должны попасть в события.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/07-observability.md` — «Sentry»
- `backend/app/sentry.py`, `backend/app/logging.py` (`sanitize_event`), `frontend/src/lib/sentry.ts` (заглушки)

## Цель

`init_sentry(settings)` и `initSentry()` инициализируют SDK только при DSN, с `request_id` в тегах и санитайзером.

## Владеет

```owned
backend/app/sentry.py
backend/tests/integration/test_sentry.py
frontend/src/lib/sentry.ts
frontend/src/lib/sentry.test.ts
```

- `backend/app/sentry.py`, `backend/tests/integration/test_sentry.py`
- `frontend/src/lib/sentry.ts`, `frontend/src/lib/sentry.test.ts`

## План

- [x] 1. Бэкенд: `sentry_sdk.init(dsn, integrations=[FastApiIntegration()], before_send=sanitize_event, traces_sample_rate=0)`; тег `request_id` из contextvars.
- [x] 2. Фронт: `@sentry/react` init по `import.meta.env.VITE_SENTRY_DSN`; `beforeSend` вырезает query у URL; тег `request_id` последнего запроса.
- [x] 3. Тесты, `verify`.

## Тесты

- `test_sentry.py`: без DSN `sentry_sdk.init` не вызван; с фиктивным DSN и тестовым транспортом — событие исключения содержит тег `request_id` и не содержит значение ключа Keitaro (ни в сообщении, ни в extra, ни в трейсбеке).
- `sentry.test.ts`: без DSN `Sentry.init` не вызван; с DSN — вызван с `beforeSend`, который удаляет query из `event.request.url`.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_sentry.py -q)
(cd frontend && npx vitest run src/lib/sentry.test.ts)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app tests)
(cd frontend && npx tsc --noEmit)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Ни один тест не обращается к сети Sentry.

## Блокеры

_(пусто)_

## Журнал

итерация 1: подключены Sentry и локальные тесты, verify пройден; дальше проверка оркестратором
