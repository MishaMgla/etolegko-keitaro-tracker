# W2-07 Приём ошибок фронта

| | |
|---|---|
| Статус | in_progress |
| Волна | 2 |
| Сложность | M |
| Требования PRD | OBS-7 (сервер) |
| Задачи техплана | T5.1 |

## Контекст

Логгер браузера (W1-11) шлёт пачки ошибок в `POST /api/client-logs`. Сервер ограничивает размер и частоту, санитизирует, пишет каждую запись отдельной строкой в `error_events` и в общий лог с `source=frontend`.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/07-observability.md` — «Приём ошибок фронта»
- `docs/implementation/03-backend-api.md` — строка `POST /api/client-logs`
- `backend/app/services/client_logs.py`, `backend/app/api/client_logs.py`, `backend/app/services/system.py` (сигнатура `record_error`), тестовый стенд

## Цель

Эндпоинт принимает пачки, отвечает 202, ограничивает 64 КБ (413) и 60 запросов в минуту с IP (429).

## Владеет

```owned
backend/app/services/client_logs.py
backend/app/api/client_logs.py
backend/tests/api/test_client_logs.py
```

- `backend/app/services/client_logs.py`, `backend/app/api/client_logs.py`
- `backend/tests/api/test_client_logs.py`

## Контракт

Сигнатуры из W0-03: `async ingest(entries, client_ip) -> int`; `RateLimiter(limit=60, window_seconds=60)` с `allow(ip) -> bool` (время — из `app.clock`). Запись — через `system.record_error(source="frontend", …, count=entry.count)` (в W2 может быть заглушкой — тест проверяет вызов через `monkeypatch`); метрика — `metrics.inc_frontend_errors(n)` (заглушка до W2-08).

## План

- [x] 1. Лимит тела 64 КБ до парсинга (`Content-Length` + чтение с ограничением) → 413 `payload_too_large`.
- [x] 2. `RateLimiter` по `request.client.host` (IP уже проставлен uvicorn из proxy headers) → 429 `rate_limited`.
- [x] 3. Валидация записей (Pydantic), обрезка, санитайзер, лог `frontend_error`, `record_error` на каждую, метрика.
- [x] 4. Тесты, `verify`.

## Тесты

`tests/api/test_client_logs.py`:
- пачка из 3 записей → 202, `record_error` вызван 3 раза с `source="frontend"` и своими `request_id`, `count` передан;
- тело 65 КБ → 413, `record_error` не вызван;
- 60 запросов за минуту → 202, 61-й → 429; после `clock.advance(61)` — снова 202;
- разные IP (`client` транспорта с разным адресом) учитываются раздельно;
- поддельный заголовок `X-Forwarded-For` в запросе (без proxy headers) не меняет IP для лимита;
- секрет в `message` → в аргументах `record_error` вырезан;
- невалидная запись (нет `message`) → 422 с `errors[].field`.

## verify

```bash verify
(cd backend && uv run pytest tests/api/test_client_logs.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Записи не схлопываются на сервере: одна запись — одна строка.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункты 1–4 — лимиты в своём route class (сначала частота, потом 64 КБ; OpenAPI не изменился), `ingest` с санитайзером и обрезкой, `frontend_errors_total` растёт на число записей (не на сумму `count`), 33 теста, `verify` и весь pytest проходят; дальше — приёмка. Замечание для владельца `app/logging.py`: `sanitize` квадратичен на строках вида `" /" + "=/" * 32000 + "?"` (~8 с на 64 КБ); здесь обойдено обрезкой до санитайзера.
