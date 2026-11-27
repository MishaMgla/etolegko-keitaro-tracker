# W1-10 Docker, compose, nginx

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | M |
| Требования PRD | NFR-2, NFR-9, NFR-11 |
| Задачи техплана | T1.11 |

## Контекст

Проверяющий запускает проект одной командой. Наружу — только порт UI на `127.0.0.1`; nginx раздаёт фронт и проксирует `/api`, `/health`, `/metrics` на бэкенд; бэкенд — один процесс; fake Keitaro — в профиле `fake`.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/01-repo-layout.md` — «Docker compose»
- `docs/implementation/00-conventions.md` — «Переменные окружения»
- `docs/implementation/07-observability.md` — «Приём ошибок фронта» (правила `X-Forwarded-For`)

## Цель

Образы собираются, `docker compose config` валиден, статические проверки конфигурации проходят локально; запуск стека проверяет оркестратор.

## Владеет

```owned
backend/Dockerfile
frontend/Dockerfile
frontend/nginx.conf
docker-compose.yml
docker-compose.e2e.yml
scripts/check_compose.sh
backend/tests/test_deploy_config.py
README.md
```

- `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`
- `docker-compose.yml`, `docker-compose.e2e.yml` (минимальный: публикует fake на `127.0.0.1:8090`, `FAKE_CONTROL_ENABLED=true`, `E2E_MODE=true`)
- `scripts/check_compose.sh`
- `backend/tests/test_deploy_config.py`

## Контракт

- `backend` стартует `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS}"`; healthcheck `GET /health`; том `app-data` → `/app/data`; непривилегированный пользователь.
- `app` (nginx): `127.0.0.1:${APP_PORT:-8080}:80`; SPA-fallback; `proxy_pass` на `backend:8000` для `/api/`, `/health`, `/metrics`; `proxy_set_header X-Forwarded-For $remote_addr` (перезапись, не дописывание); `Origin` не трогается; зависит от `backend: service_healthy`.
- `fake-keitaro`: профиль `fake`, без публикации портов в основном compose; бэкенд получает `KEITARO_BASE_URL=http://fake-keitaro:8090/admin_api/v1` через `${KEITARO_BASE_URL:-…}` по профилю.

## План

- [x] 1. `backend/Dockerfile` (uv, многоэтапная сборка, пользователь `app`).
- [x] 2. `frontend/Dockerfile` (npm ci → vite build → nginx), `nginx.conf`.
- [x] 3. `docker-compose.yml`, `docker-compose.e2e.yml`.
- [x] 4. `scripts/check_compose.sh`: `docker compose config -q` для обоих вариантов, если Docker есть; иначе — пропуск с сообщением.
- [x] 5. `backend/tests/test_deploy_config.py` — статические проверки конфигурации (без Docker).
- [x] 6. Раздел «Запуск» в `README.md`: `docker compose up` (эмулятор), профиль `fake`, порт, переменные из `.env.example`.
- [x] 7. `verify`.

## Тесты

`backend/tests/test_deploy_config.py` (читает файлы как текст/YAML):
- `test_backend_single_worker` — команда запуска содержит `--workers 1` (NFR-9).
- `test_only_ui_port_published_on_localhost` — в `docker-compose.yml` порты есть только у `app` и начинаются с `127.0.0.1:` (NFR-11).
- `test_fake_in_profile` — у `fake-keitaro` `profiles: ["fake"]`, портов нет.
- `test_nginx_overwrites_xff` — в `nginx.conf` есть `proxy_set_header X-Forwarded-For $remote_addr;` и нет `$proxy_add_x_forwarded_for`.
- `test_nginx_proxies_api_health_metrics` — `location` для `/api/`, `/health`, `/metrics` с `proxy_pass http://backend:8000`.
- `test_backend_runs_migrations_and_proxy_headers` — команда содержит `alembic upgrade head` и `--proxy-headers`.
- `test_backend_non_root` — в Dockerfile есть `USER` не root.

## verify

```bash verify
(cd backend && uv run pytest tests/test_deploy_config.py -q)
bash -n scripts/check_compose.sh
```

Запускается оркестратором **после слияния волны 1** (нужен Dockerfile fake из W1-05):

```bash verify-orchestrator
scripts/check_compose.sh
docker compose build
KEITARO_PROFILE=fake KEITARO_API_KEY=fake-local-key docker compose --profile fake up -d --wait
curl -fsS http://127.0.0.1:${APP_PORT:-8080}/health
docker compose --profile fake down -v
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит.
- [ ] [оркестратор] `verify-orchestrator` проходит после слияния волны 1.
- [x] Изменены только файлы из «Владеет».
- [ ] [оркестратор] С хоста недоступен порт бэкенда (`curl 127.0.0.1:8000` не отвечает).
- [x] Раздел «Запуск» README описывает оба способа: Docker (эмулятор и `fake`) и локально (`make setup && make dev`).

## Блокеры

_(пусто)_

## Журнал

итерация 1: сделаны пункты 1–7 (`verify` и `scripts/check_compose.sh` проходят; образы и стек не собирались и не запускались — шаги Dockerfile повторены локально, `nginx.conf` проверен локальным nginx); дальше — оркестратору: `verify-orchestrator` после W1-05 (compose ждёт `python` в образе fake и порт 8090), проверить `/health` после `docker compose restart backend` (nginx запоминает IP бэкенда; при автоперезапуске самим Docker это не покрыто `restart: true`); W3-07: подсеть стека — `DOCKER_SUBNET`, в e2e — `E2E_DOCKER_SUBNET` (в `.env.example` этих переменных нет); новый вход сборки фронта (например, `public/`) нужно добавить в `COPY`.
