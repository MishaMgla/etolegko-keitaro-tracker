# W4-07 Безопасность и NFR-проверки

| | |
|---|---|
| Статус | review |
| Волна | 4 |
| Сложность | M |
| Требования PRD | OBS-4, SUB-7, NFR-1, NFR-5, NFR-9, NFR-11 |
| Задачи техплана | T5.1 (через nginx), T6.10 (часть) |

## Контекст

Сквозные проверки, которые возможны только когда все приёмники и слои уже есть: ключ Keitaro не утекает **ни в один** приёмник; стек соответствует NFR; лимит частоты работает через nginx и не обманывается поддельным `X-Forwarded-For`.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/07-observability.md` — «Санитайзер»
- `docs/implementation/test-matrix.md` — строки OBS-4, SUB-7, NFR-1, NFR-5, NFR-9, NFR-11
- тестовый стенд, `docker-compose.yml`, `frontend/nginx.conf`

## Цель

Автотесты доказывают отсутствие утечек ключа и соответствие NFR; скрипт проверяет прокси на живом стеке.

## Владеет

```owned
backend/tests/integration/test_no_secret_leak.py
backend/tests/test_nfr.py
scripts/check_proxy.sh
```

- `backend/tests/integration/test_no_secret_leak.py`, `backend/tests/test_nfr.py`
- `scripts/check_proxy.sh`

## Тесты

`test_no_secret_leak.py` — ключ `test-key-12345` (и фиктивный DSN) в: заголовке запроса клиента Keitaro, тексте ошибки 406 от мока, URL с query, сообщении исключения в сервисе, `context` ошибки фронта (`/api/client-logs`). Проверяется отсутствие ключа в: захваченном stdout, файле логов, всех строках `error_events` и `operation_log`, `stream_pushes.error_detail`, телах ответов API, событии Sentry (тестовый транспорт).

`test_nfr.py`:
- NFR-1: в `backend/uv.lock` есть fastapi, sqlalchemy, alembic, aiosqlite; в `frontend/package-lock.json` — react, @tanstack/react-query; `components.json` (shadcn) существует;
- NFR-9: команда запуска бэкенда в Dockerfile/compose содержит `--workers 1`;
- NFR-5: `frontend/dist` (если собран — иначе тест собирает `vite build` с `VITE_*` пустыми) не содержит строки `KEITARO_API_KEY` и тестового значения ключа.

`scripts/check_proxy.sh` (для оркестратора, против поднятого стека): 61 POST на `/api/client-logs` через nginx → последний 429; запрос с поддельным `X-Forwarded-For: 1.2.3.4` не обходит лимит; `curl 127.0.0.1:8000` не отвечает (порт бэкенда не опубликован).

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_no_secret_leak.py tests/test_nfr.py -q)
(cd backend && uv run ruff check app tests && uv run ruff format --check app tests && uv run mypy app tests)
bash -n scripts/check_proxy.sh
```

```bash verify-orchestrator
KEITARO_PROFILE=fake KEITARO_API_KEY=fake-local-key docker compose --env-file /dev/null --profile fake up -d --build --wait
scripts/check_proxy.sh
docker compose --env-file /dev/null --profile fake down -v
```

## Критерии приёмки

- [ ] Все тесты из «Тесты» существуют и проходят.
- [ ] `verify` проходит; `verify-orchestrator` проходит при приёмке.
- [x] Изменены только файлы из «Владеет».
- [ ] Найденная утечка не «чинится» в тесте: блокер с указанием приёмника, исправление поручает оркестратор.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: добавлены проверки утечек, NFR и прокси; дальше — проверить интеграционный тест и verify у раннера.
- итерация 2: NFR-тесты, Ruff, mypy и синтаксис скрипта проходят; интеграционный pytest завершён по таймауту в песочнице; дальше — полный verify у раннера.
