# Логирование и мониторинг

Цель: любую ошибку пользователя можно найти за минуту и связать фронт → бэкенд → вызов Keitaro. Внешняя инфраструктура для этого не нужна. Sentry подключается по желанию.

## Сквозной `request_id`

- Фронт генерирует `X-Request-ID` (UUID) на каждый запрос к API. Если заголовка нет, его создаёт бэкенд.
- Бэкенд кладёт ID в контекст structlog: он есть во всех строках лога этого запроса, в `operation_log` и `error_events`.
- ID возвращается в заголовке ответа и в теле ошибки (`{"detail", "code", "request_id"}`). Фронт показывает его в toast ошибки («Код: 3f2a…») — по нему проблему находят в логах.

## Логи бэкенда

- **structlog**, вывод в stdout. `LOG_FORMAT=console` — цветной и читаемый для разработки, `json` — по строке JSON на событие, для Docker и сбора логов. Уровень задаётся `LOG_LEVEL`.
- Дополнительно — файл `data/logs/app.log` с ротацией (10 МБ × 5 файлов), всегда в JSON.
- Логи uvicorn и SQLAlchemy перенаправлены в тот же structlog, чтобы был один формат.

**Что пишется:**

| Событие | Уровень | Поля |
|---|---|---|
| HTTP-запрос к нашему API | INFO (5xx — ERROR) | `method`, `path`, `status`, `duration_ms`, `request_id` |
| Вызов Keitaro | INFO (4xx — WARNING, 5xx и сеть — ERROR) | `keitaro_method`, `keitaro_path`, `status`, `duration_ms`, тело ошибки |
| Бизнес-событие (create, rollback, push, conflict, fetch) | INFO / WARNING | `campaign_id`, `stream_id`, итог |
| Необработанное исключение | ERROR | traceback + контекст запроса |
| Ошибка с фронта | ERROR | см. ниже, `source=frontend` |

**Маскирование:** заголовок `Api-Key`, переменные `*KEY*`, `*TOKEN*`, `*DSN*` и поле `token` из ответа Keitaro заменяются на `***`. Это делает отдельный процессор structlog, на него есть тест.

## Логи фронтенда

- `src/lib/logger.ts` перехватывает:
  - необработанные ошибки (`window.onerror`) и отклонённые промисы (`unhandledrejection`);
  - падения рендера (React Error Boundary с экраном «Что-то пошло не так» и кнопкой перезагрузки);
  - ответы API 5xx и сетевые ошибки (через обработчик ошибок TanStack Query).
- Ошибки отправляются в `POST /api/client-logs` (пачками, не чаще раза в 2 секунды, одинаковые схлопываются). Поля: `level`, `message`, `stack`, `url`, `user_agent`, `request_id`, `context`.
- Бэкенд пишет их в общий лог с `source=frontend` и в таблицу `error_events`. Эндпоинт ограничен по размеру тела и частоте: это защита от зацикленной ошибки.
- В dev-режиме всё дополнительно выводится в консоль браузера.

## Мониторинг

| Эндпоинт | Что отдаёт |
|---|---|
| `GET /health` | Liveness: процесс жив. Всегда 200 |
| `GET /health/ready` | Readiness: БД доступна, миграции на последней ревизии. Keitaro **не пингуем**: эмулятор журналирует каждый вызов, поэтому показываем статус **последнего реального** вызова (время, код, ошибка) |
| `GET /metrics` | Prometheus-метрики (`prometheus-fastapi-instrumentator`) |
| `GET /api/system/status` | Сводка для UI: версия, ревизия миграций, статус БД, последний вызов Keitaro, счётчики ошибок за 24 ч |
| `GET /api/system/errors?source=&limit=` | Последние ошибки из `error_events` |

**Метрики:**
- стандартные HTTP: количество, длительность, коды по эндпоинтам;
- `keitaro_requests_total{method, path, status}` и `keitaro_request_duration_seconds`;
- `editor_push_total{result=ok|conflict|error|timeout_recovered}`;
- `campaign_create_total{result=ok|rolled_back|rollback_failed}`;
- `frontend_errors_total`.

В docker-compose Docker сам проверяет `/health` (healthcheck). Prometheus и Grafana в compose **не поднимаем** (лишнее для тестового), но `/metrics` готов к подключению.

## Страница «Система» во фронте

Небольшой раздел в навигации:
- статус: БД, миграции, последний вызов Keitaro (зелёный, жёлтый или красный), версия;
- таблица последних ошибок (бэкенд и фронт) с фильтром по источнику и раскрытием стека;
- поиск по `request_id`.

Так проверяющий видит мониторинг, не настраивая ничего внешнего.

## Sentry (необязательно)

Если заданы `SENTRY_DSN` и `VITE_SENTRY_DSN`, ошибки дополнительно уходят в Sentry (`sentry-sdk[fastapi]`, `@sentry/react`) с тем же `request_id` в тегах. Без DSN Sentry полностью выключен, и всё работает локально.
