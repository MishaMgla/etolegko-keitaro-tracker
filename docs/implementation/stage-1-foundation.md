# Этап 1. Фундамент

**Цель:** скелет, на котором всё остальное собирается без переделок: конфиг и профили, БД со всеми таблицами, логирование с request_id и санитайзером, клиент Keitaro, fake Keitaro, каталог, каркас фронта, Docker и CI.
**Требования:** CAT-1..3, OBS-1..6, DEV-1, QA-3, NFR-1..5, NFR-7..11.
**Готово, когда:** на чистом клоне `docker compose up` (и `--profile fake`) поднимает пустой UI и API; `/health/ready` = 200; автокомплит работает на fake; CI зелёный.

## T1.1 Каркас репозитория и инструменты
- `backend/` (uv, pyproject с ruff/mypy/pytest-настройками), `fake_keitaro/`, `frontend/` (Vite + React + TS strict + Tailwind v4 + shadcn init), `e2e/` (Playwright, пустой smoke-тест).
- `Makefile` с командами из [00-conventions.md](00-conventions.md#команды-makefile-в-корне), `.env.example` со всеми переменными, `.gitignore`.
- **Тесты:** `make lint` и `make test` проходят на пустом проекте.
- **DoD:** `make setup && make lint && make test` с нуля.

## T1.2 Конфиг и профили (`app/config.py`)
- `Settings` (pydantic-settings) со всеми переменными; вычисляемые `db_path`, `log_dir` от `DATA_DIR/KEITARO_PROFILE`; валидация: `KEITARO_PROFILE ∈ {emulator, fake}`, ключ не короче 8 символов, URL валиден; URL по умолчанию зависит от профиля.
- Множество `secret_values` для санитайзера.
- **Тесты:** профили дают разные пути и URL по умолчанию; ключ короче 8 символов → ошибка запуска с понятным текстом.

## T1.3 БД и миграция `0001_initial`
- `app/db.py`: `read_engine` (BEGIN) и `write_engine` (BEGIN IMMEDIATE), PRAGMA на connect, `read_session()` и `write_tx()` — короткие сессии; `UTCDateTime` с `ValueError` и фиксированным форматом.
- `app/models.py`: все таблицы из [02-data-model.md](02-data-model.md) с CHECK и индексами, включая частичный `ux_pushes_pending`.
- Alembic async `env.py`, `render_as_batch=True`, миграция `0001_initial`.
- Проверка `meta.keitaro_base_url` при старте (lifespan): записать при первом старте, при несовпадении — отказ.
- **Тесты:** чтение в `read_session` не блокирует параллельную `write_tx`; транзакция не остаётся открытой после выхода из хелпера (`in_transaction()` = False); миграция применяется на пустом файле; `alembic downgrade base && upgrade head`; CHECK отклоняют `removed + pinned`, долю 101; второй `pending` на поток → IntegrityError; запись с наивной датой → ошибка; несовпадение `keitaro_base_url` → отказ старта; две параллельные `write_tx` не падают с `database is locked` (busy_timeout).
- **DoD:** схема совпадает с документом (тест сравнивает `inspect()` с ожидаемым списком колонок).

## T1.4 Логирование и санитайзер (`app/logging.py`)
- По [07-observability.md](07-observability.md#бэкенд): structlog, console/json, stdlib-логи через ProcessorFormatter, файл с ротацией (сама ротация — T5.3, здесь базовый хендлер).
- `sanitize()` по ключам, по значению, обрезка query.
- **Тесты:** unit санитайзера (вложенные структуры, значение внутри строки, URL); захват stdout — JSON валиден, есть `request_id`.

## T1.5 Ошибки и middleware (`app/errors.py`, `app/observability.py`)
- `DomainError(code, http_status, detail, context, errors)` и подклассы из [03-backend-api.md](03-backend-api.md#общие-правила).
- `RequestContextMiddleware` (ASGI), `OriginCheckMiddleware`, обработчики `DomainError`, `RequestValidationError`, `Exception`.
- **Тесты:** request_id генерируется и возвращается; переданный валидный — сохраняется; невалидный — заменяется; 422 содержит `errors[].field`; 500 не раскрывает трейсбек в ответе; POST с чужим Origin → 403; POST без Origin → 403; GET с чужим Origin — разрешён; Origin `http://127.0.0.1:<APP_PORT>` при нестандартном `APP_PORT` — разрешён; 502 `DomainError` пишется в `error_events`.

## T1.6 Клиент Keitaro (`app/keitaro/`)
- По [04-keitaro-client-and-fake.md](04-keitaro-client-and-fake.md): методы, схемы, иерархия ошибок с `may_have_applied`, повтор GET при `ConnectError`, лог + метрика + `meta.last_keitaro_call` на каждый вызов.
- **Тесты (respx / MockTransport):** каждый метод на фикстурах; 401/404/406/500, `ConnectError`, `ConnectTimeout`, `PoolTimeout`, `ReadTimeout`, `ReadError`, `RemoteProtocolError` → правильный класс и `may_have_applied`; `offer_id` извлекается из текста 406; GET повторяется один раз при ConnectError, POST/PUT — никогда; `X-Request-ID` прокидывается; тело ошибки в логе санитизировано.

## T1.7 Fake Keitaro (`fake_keitaro/`)
- По [04-keitaro-client-and-fake.md](04-keitaro-client-and-fake.md#fake-keitaro-fake_keitaro): состояние, сид из фикстур, все эндпоинты, `/__fake__/*`, режимы сбоев, журнал вызовов. Dockerfile.
- **Тесты (в `fake_keitaro/tests`):** PUT заменяет список и сохраняет `id` привязки; 406 на неизвестный оффер и неизвестный `state`; `disabled` сохраняется; DELETE кампании → 404 на потоки; каждый режим сбоя (`timeout_after_apply` и `status_500_after_apply` применяют изменение, `timeout_before`, `close_connection`, `status_500` — нет; `status_406_offer` возвращает ID из тела); `times` ограничивает число срабатываний; reset; журнал вызовов.
- **Контракт (QA-3):** `backend/tests/contract/test_fake_parity.py` — ключи ответов fake ⊇ ключи, которые парсит клиент, и совпадают с фикстурами.

## T1.8 Каталог (`services/catalog.py`, `api/catalog.py`)
- Кэш офферов: синхронизация при старте (если пуст/устарел, в фоне, не блокируя старт), `POST /api/offers/refresh`, транзакционная замена (CAT-1).
- Поиск с ранжированием и `exclude_stream_id` до лимита (CAT-2) — SQL по `name_lc`, `id`, JSON `countries` (через `json_each`).
- `GET /api/catalog` + выбор значений по умолчанию (CAT-3), кэш в памяти.
- **Тесты:** CAT-1 (совпадение с моком, TTL → ноль вызовов, 5xx сохраняет кэш), CAT-2 (три запроса из PRD, 21-й результат при исключении), CAT-3 (три случая выбора по умолчанию).

## T1.9 Health и системный минимум
- `/health`, `/health/ready` (ревизия Alembic = head), `meta.last_keitaro_call` в ответе.
- Минимальный `GET /api/system/status` (`version`, `profile`, `keitaro_base_url`, `db`, `migration_revision`, `last_keitaro_call`) — нужен индикатору профиля во фронте; счётчики ошибок добавляются в T5.5.
- **Тесты:** ready → 503 на БД со старой ревизией (OBS-5); `/health`, `/health/ready`, `/api/system/status` не вызывают Keitaro (счётчик respx = 0, OBS-6).

## T1.10 Каркас фронта
- Роутинг, `Layout`, `ErrorBoundary`, `Toaster`, API-клиент с `X-Request-ID` и `ApiError`, TanStack Query с глобальными настройками, страницы-заглушки, индикатор профиля.
- Vite proxy `/api` → `localhost:8000` для dev.
- **Тесты:** `api/client` (заголовок, разбор ошибки, сетевая ошибка).

## T1.11 Docker и compose
- `backend/Dockerfile` (uv, непривилегированный пользователь, `alembic upgrade head && uvicorn --workers 1`), `frontend/Dockerfile` (build → nginx), `nginx.conf` (SPA fallback, proxy `/api`, `/health`, `/metrics`, `X-Forwarded-For`), `fake_keitaro/Dockerfile`.
- `docker-compose.yml` по [01-repo-layout.md](01-repo-layout.md#docker-compose): порт только `127.0.0.1:${APP_PORT}`, healthcheck, том, профиль `fake`; uvicorn с `--proxy-headers --forwarded-allow-ips` (подсеть compose); nginx перезаписывает `X-Forwarded-For` и пробрасывает `Origin`.
- `make backup` (скрипт на Python `sqlite3.Connection.backup`).
- **Проверка:** `docker compose up` и `KEITARO_PROFILE=fake docker compose --profile fake up` на чистом клоне; `docker compose ps` — healthy; с хоста недоступен порт backend.

## T1.12 CI (`.github/workflows/ci.yml`)
- Джобы:
  - `backend`: `uv sync` → ruff, mypy → pytest **без внешней сети** (`pytest-socket`: `--disable-socket --allow-hosts=127.0.0.1,localhost`) с покрытием; пороги: `services/` ≥ 80% (`coverage report --include='app/services/*' --fail-under=80`), `services/shares.py` = 100%; perf-тесты исключены (`-m 'not perf'`) и идут отдельным шагом `pytest -m perf`;
  - `types`: поднять бэкенд → `make types` → `git diff --exit-code frontend/src/api/schema.d.ts`;
  - `fake`: pytest;
  - `frontend`: npm ci, eslint, prettier --check, tsc, vitest;
  - `e2e`: сборка образов (с сетью) → `docker compose -f docker-compose.yml -f docker-compose.e2e.yml --profile fake up -d` → ожидание `/health/ready` и прогрева каталога → `npx playwright install --with-deps chromium` → Playwright (1 worker); трассировки в артефакты при падении; на этом этапе — smoke «страница открывается»;
  - `docker`: сборка образов.
- Кэш uv и npm. Секретов в CI нет.
- **DoD:** все джобы зелёные на PR этапа 1.

## T1.13 README (черновик)
- Что это, быстрый старт двумя способами, профили, переменные окружения, команды. Дополняется на каждом этапе, финализируется в T6.6.
