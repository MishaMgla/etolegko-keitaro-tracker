# etolegko-keitaro-tracker

Обёртка над рекламным трекером Keitaro:
- **создаватор кампаний** — имя + гео + оффер превращаются в кампанию с двумя потоками;
- **редактор кампаний** — добавление и удаление офферов.

Стек: FastAPI + SQLAlchemy + Alembic + SQLite, React + Vite + TypeScript + shadcn/ui.

> Черновик. Проект в разработке: подробные инструкции появятся здесь вместе с кодом.

## Структура

| Каталог | Что внутри |
|---|---|
| `backend/` | API на FastAPI |
| `fake_keitaro/` | локальный эмулятор Keitaro Admin API для разработки и тестов |
| `frontend/` | интерфейс на React |
| `e2e/` | сквозные тесты Playwright |
| `docs/` | требования, план, описание реализации |

## Запуск

Профиль определяет, с каким Keitaro работает приложение. У каждого профиля своя база данных.

| `KEITARO_PROFILE` | Keitaro | `KEITARO_API_KEY` |
|---|---|---|
| `emulator` (по умолчанию) | тестовый эмулятор Keitaro | выданный ключ |
| `fake` | локальный fake Keitaro из этого репозитория | `fake-local-key` |

Все переменные с пояснениями перечислены в [.env.example](.env.example). Файл `.env` в git не
попадает; ключ API хранится только в нём.

### Docker

Нужен Docker с Compose 2.24.4 или новее.

С эмулятором:

```bash
cp .env.example .env   # впишите KEITARO_API_KEY
docker compose up --build
```

С fake Keitaro (настоящий ключ не нужен, эмулятор не вызывается) нужны **и** переменная профиля,
**и** флаг `--profile fake`:

```bash
KEITARO_PROFILE=fake KEITARO_API_KEY=fake-local-key KEITARO_BASE_URL= docker compose --profile fake up --build
```

Пустой `KEITARO_BASE_URL=` перекрывает адрес из `.env`. Если в профиле fake он всё же указывает на
эмулятор, бэкенд не запустится.

Интерфейс откроется на http://127.0.0.1:8080. Миграции БД выполняются сами при старте бэкенда.

- Наружу опубликован только порт интерфейса и только на `127.0.0.1`. Через него же доступны `/api`,
  `/health` и `/metrics`; порты бэкенда и fake Keitaro с хоста недоступны.
- Другой порт: `APP_PORT=9000` в `.env` или перед командой.
- Оставьте `KEITARO_BASE_URL` незаданным: адрес выбирается по профилю. Заданное значение имеет
  приоритет, и `localhost` в нём указывает на сам контейнер.
- `DATA_DIR` и `FORWARDED_ALLOW_IPS` из `.env` в Docker не используются.
- Внутренней сети назначена подсеть `10.213.57.0/24`. Если она уже занята, задайте другую:
  `DOCKER_SUBNET=10.213.99.0/24`.
- Данные лежат в томе `app-data` и переживают перезапуск.

Остановить: `docker compose down`, для профиля fake — `docker compose --profile fake down`. Флаг `-v`
дополнительно удаляет том вместе с базами обоих профилей.

### Локально

Нужны: Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22.22 или новее, npm, make.

```bash
cp .env.example .env   # профиль и ключ API; для fake: KEITARO_PROFILE=fake, ключ fake-local-key
make setup && make migrate && make dev
```

`make migrate` нужен перед первым запуском и после появления новых миграций; дальше достаточно
`make dev`. База создаётся в `backend/data/<профиль>/app.db`.

| Сервис | Адрес |
|---|---|
| Фронт | http://localhost:5173 |
| Бэкенд | http://localhost:8000/health |
| Fake Keitaro | http://localhost:8090/__fake__/ping |

## Команды

| Команда | Что делает |
|---|---|
| `make setup` | ставит зависимости всех пакетов строго по lock-файлам |
| `make dev` | бэкенд, фронт и fake Keitaro локально |
| `make test` | pytest бэкенда и fake, vitest фронта |
| `make lint` | ruff, mypy, eslint, prettier, tsc |
| `make e2e` | Playwright (пока тесты пропущены) |
| `make migrate` | миграции БД текущего профиля |
| `make up` / `make down` | `docker compose up -d --build` / `down` |
| `make types` | TypeScript-типы фронта из OpenAPI бэкенда |
| `make backup` | пока заглушка |

## Документация

- [Оглавление](docs/README.md)
- [Требования (PRD)](docs/prd/README.md) и [исходное ТЗ](docs/spec/README.md)
- [План](docs/plan/README.md) и [реализация](docs/implementation/README.md)
- [API Keitaro](docs/keitaro-api/README.md)
