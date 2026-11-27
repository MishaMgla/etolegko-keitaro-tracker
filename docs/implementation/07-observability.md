# Реализация наблюдаемости

Что и зачем — [plan/observability.md](../plan/observability.md). Здесь — как.

## Бэкенд

### `app/logging.py`
- `configure_logging(settings)`: structlog с процессорами `merge_contextvars` → `add_log_level` → `TimeStamper(fmt="iso", utc=True)` → **`sanitize`** → `ConsoleRenderer` или `JSONRenderer`.
- Логи stdlib (uvicorn, sqlalchemy, httpx) направляются в structlog через `ProcessorFormatter`; `sqlalchemy.engine` на WARNING, `httpx` на WARNING (свои логи вызовов Keitaro пишем сами).
- Файл: `RotatingFileHandler(data/<profile>/logs/app.log, maxBytes=10 МБ, backupCount=5)` с `JSONRenderer`, если `LOG_FILE_ENABLED`.

### Санитайзер (`sanitize`)
- Одна функция `sanitize(value) -> value`, используется: процессор structlog, сериализация `error_events`/`operation_log`/`stream_pushes.error_detail`, `context.keitaro_message` в ответах API, `before_send` Sentry.
- Рекурсивно по dict/list/tuple; ключи (без учёта регистра) `api-key`, `api_key`, `apikey`, `authorization`, `token`, `password`, `secret`, `dsn`, а также содержащие `key`/`token`/`secret` → `"***"`.
- По значению: множество секретов из `Settings` (`KEITARO_API_KEY`, `SENTRY_DSN`) вырезается из любых строк (`str.replace` → `***`); короткие ключи запрещены на входе (`KEITARO_API_KEY` ≥ 8 символов), поэтому порог длины не нужен.
- Трейсбеки: процессор форматирует исключение в строку **до** санитайзера (`format_exc_info` → `sanitize`), чтобы секрет из сообщения исключения не прошёл в вывод. Тест проверяет итоговый вывод с трейсбеком и событие Sentry с фиктивным транспортом.
- URL: query-строка отбрасывается (`urlsplit(...)._replace(query="")`).
- Тест `tests/unit/test_sanitizer.py` + интеграционный `tests/integration/test_no_secret_leak.py`: фиктивный ключ в заголовке, во вложенном поле, в URL и в тексте ошибки Keitaro (respx) → ни в захваченном stdout, ни в файле, ни в `error_events`, ни в ответе API.

### Middleware (`app/observability.py`)
- `RequestContextMiddleware` (чистый ASGI, не `BaseHTTPMiddleware`): берёт или генерирует `X-Request-ID` (валидирует UUID, иначе генерирует), кладёт в `structlog.contextvars`, добавляет в ответ, пишет access-лог `http_request` (`method`, `path` без query, `status`, `duration_ms`); 5xx → ERROR.
- `OriginCheckMiddleware`: изменяющие методы на `/api/*` — проверка `Origin` (см. [03-backend-api.md](03-backend-api.md#общие-правила)).
- Обработчики ошибок: `DomainError` → единый формат; **`DomainError` со статусом ≥ 500 (в том числе 502 от Keitaro) тоже пишется в `error_events`** с `request_id`; `RequestValidationError` → 422 с `errors[]` (`loc` → `field` через точку); любое другое исключение → 500 `internal_error`, ERROR с трейсбеком, запись в `error_events`. Если запись в БД не удалась — только stdout.

### Метрики
- `prometheus-fastapi-instrumentator` с группировкой путей по шаблону роутов; `/metrics` исключён из собственных метрик.
- Свои: `keitaro_requests_total{method,path_template,status}`, `keitaro_request_duration_seconds{method,path_template}`, `editor_push_total{result}` (`ok`, `conflict`, `failed`, `recovered`, `outcome_unknown`), `campaign_create_total{result}` (`ok`, `rolled_back`, `rollback_failed`), `frontend_errors_total`.
- `path_template` для Keitaro задаётся в клиенте явно (`/streams/{id}`), не выводится из URL.

### Приём ошибок фронта (`POST /api/client-logs`)
- Лимит тела 64 КБ проверяется до парсинга (по `Content-Length` и чтению с ограничением) → 413.
- Rate limit: in-memory скользящее окно 60 запросов/мин на IP клиента → 429. IP определяется **одним слоем**: uvicorn `--proxy-headers --forwarded-allow-ips=$FORWARDED_ALLOW_IPS` (только адрес nginx), nginx **перезаписывает** `X-Forwarded-For` значением `$remote_addr` (клиентский заголовок не доверяется). Приложение читает только `request.client.host`.
- Каждая запись: обрезка `message`/`stack` до 4 КБ, санитайзер, лог `frontend_error` с `source=frontend`, **отдельная строка** в `error_events` со своим `request_id` и `count` из клиента (схлопывание делает только клиент).

### Health
- `/health` — без обращений к БД.
- `/health/ready` — `SELECT 1`, сравнение `alembic_version` с head из скрипта миграций; 503 при расхождении. Keitaro не вызывается; в ответе `meta.last_keitaro_call`.

### Sentry (P2)
- `sentry_sdk.init(dsn, integrations=[FastApiIntegration()], before_send=sanitize_event, traces_sample_rate=0)`, только если DSN задан; тег `request_id`.

## Фронтенд

### `src/lib/logger.ts`
- `report(entry)`: нормализация (`message`, `stack` ≤ 4 КБ), `fingerprint` = message + первая строка стека; если такой уже в очереди — `count++`.
- Очередь ≤ 50 (при переполнении вытесняется самая старая); флаш раз в 2 с и при `visibilitychange=hidden` (через `navigator.sendBeacon`, если доступен).
- Пачка: добавлять записи, пока сериализованный JSON ≤ 48 КБ и записей ≤ 20; остаток — в следующий флаш.
- Ошибка отправки (сеть, 413, 429, 5xx) → пачка отбрасывается, ошибка **не** логируется через `report` (защита от петли); в dev — `console.warn`.
- Источники: `window.onerror`, `unhandledrejection`, `ErrorBoundary`, `ApiError` со статусом ≥ 500 или 0.
- В dev дополнительно `console.error`.

### `ErrorBoundary`
- Экран «Что-то пошло не так» с кнопкой «Перезагрузить» и кодом последнего запроса; сообщает в логгер.
