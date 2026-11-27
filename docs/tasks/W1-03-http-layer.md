# W1-03 HTTP-слой: request_id, ошибки, Origin

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | M |
| Требования PRD | OBS-1, OBS-2, NFR-7, NFR-11 |
| Задачи техплана | T1.5 |

## Контекст

Каждый запрос получает `request_id`, пишет access-лог, ошибки приходят в едином формате, изменяющие запросы принимаются только с разрешённого `Origin`. Всё это ставится одной функцией `install(app, settings)`, которую уже вызывает `main.py`.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/07-observability.md` — раздел «Middleware»
- `docs/implementation/03-backend-api.md` — «Общие правила»
- `backend/app/observability.py`, `backend/app/errors.py` (контракт волны 0)

## Цель

`install()` подключает ASGI-middleware request_id + access-лог, проверку Origin и обработчики ошибок; ответы соответствуют `ErrorResponse`.

## Владеет

```owned
backend/app/observability.py
backend/tests/api/test_http_layer.py
backend/tests/api/__init__.py
```

- `backend/app/observability.py`
- `backend/tests/api/test_http_layer.py`

## Контракт

- Не меняется: `install(app: FastAPI, settings: Settings) -> None`.
- Обработчик `DomainError` со статусом ≥ 500 и необработанных исключений вызывает `app.services.system.record_error(...)` — сигнатура из W0-03, реализует W2-06; в тестах этой задачи она подменяется `monkeypatch`. Если `record_error` бросает исключение — ответ всё равно уходит, событие пишется в лог.
- Использует `app.logging.sanitize` и `get_logger` — рабочий минимум из W0-03 (полная реализация W1-02 может ещё не быть; тесты этой задачи не проверяют маскирование по значению).

## План

- [x] 1. Чистый ASGI `RequestContextMiddleware`: валидация входящего `X-Request-ID` (UUID) или генерация, `structlog.contextvars`, заголовок в ответе, лог `http_request` (`method`, `path` без query, `status`, `duration_ms`), уровень ERROR для 5xx.
- [x] 2. `OriginCheckMiddleware` для POST/PUT/PATCH/DELETE на `/api/*`: `Origin` обязателен и входит в `settings.allowed_origins`, иначе 403 `origin_forbidden`.
- [x] 3. Обработчики: `DomainError` → `ErrorResponse`; `RequestValidationError` → 422 с `errors[].field` (`loc` без `body` через точку); прочие → 500 `internal_error` без трейсбека в ответе, ERROR-лог с трейсбеком, `record_error`.
- [x] 4. Тесты (на тестовом приложении с временными роутами), `verify`.

## Тесты

`tests/api/test_http_layer.py`:
- `test_request_id_generated` — без заголовка → в ответе UUID.
- `test_request_id_preserved` — валидный UUID возвращается тот же.
- `test_request_id_invalid_replaced` — `X-Request-ID: abc` → новый UUID.
- `test_access_log_fields` — захват логов: `method`, `path`, `status`, `duration_ms`, `request_id`; query отброшен.
- `test_domain_error_format` — роут бросает `DomainError("push_conflict", 409, "…", context={"x":1})` → 409, тело с `detail`, `code`, `request_id`, `context`.
- `test_validation_error_fields` — POST с телом `{"geo": [1]}` против модели → 422, `errors[0].field == "geo.0"`.
- `test_unhandled_500_hides_traceback` — роут бросает `RuntimeError("secret")` → 500 `internal_error`, в теле нет `RuntimeError`, `record_error` вызван.
- `test_5xx_domain_error_recorded` — `DomainError(...,502)` → `record_error` вызван с `request_id`.
- `test_record_error_failure_does_not_break_response` — `record_error` бросает → клиент всё равно получает 502 в формате `ErrorResponse`.
- `test_origin_required_for_post` — POST без Origin → 403; с чужим → 403; с разрешённым → проходит.
- `test_origin_not_required_for_get` — GET с чужим Origin → 200.
- `test_origin_custom_app_port` — `APP_PORT=9090` → `http://127.0.0.1:9090` разрешён.

## verify

```bash verify
(cd backend && uv run pytest tests/api/test_http_layer.py tests/test_app_contracts.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Middleware — чистый ASGI (не `BaseHTTPMiddleware`).
- [x] Ни один ответ не содержит трейсбек или текст исключения необработанной ошибки.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: `RequestContextMiddleware` с access-логом `http_request` и тестами; дальше — проверка Origin.
- итерация 1: проверка `Origin` для изменяющих запросов на `/api/*` с тестами; дальше — обработчики ошибок.
- итерация 1: обработчики `DomainError`, валидации, HTTP-ошибок фреймворка (сверх плана: 404/405 тоже в `ErrorResponse`) и 500 с `record_error`, тесты; дальше — проверка `verify` и критериев.
- итерация 1: `verify` проходит (206 тестов, ruff, mypy), весь набор бэкенда — 402 passed, критерии отмечены; задача готова.
