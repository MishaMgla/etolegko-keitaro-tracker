# etolegko-keitaro-tracker

Обёртка над рекламным трекером Keitaro:
- **создаватор кампаний** — имя + гео + оффер превращаются в кампанию с двумя потоками;
- **редактор кампаний** — добавление и удаление офферов.

Стек: FastAPI + SQLAlchemy + Alembic + SQLite, React + Vite + TypeScript + shadcn/ui.

> Черновик. Проект в разработке: сейчас в репозитории каркас пакетов и инструменты. Миграции,
> запуск в Docker и подробные инструкции появятся здесь вместе с кодом.

## Структура

| Каталог | Что внутри |
|---|---|
| `backend/` | API на FastAPI |
| `fake_keitaro/` | локальный эмулятор Keitaro Admin API для разработки и тестов |
| `frontend/` | интерфейс на React |
| `e2e/` | сквозные тесты Playwright |
| `docs/` | требования, план, описание реализации |

## Быстрый старт

Нужны: Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22.22 или новее, npm, make.

```bash
cp .env.example .env   # профиль и ключ API; для fake: KEITARO_PROFILE=fake, ключ fake-local-key
make setup && make dev
```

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
| `make migrate` | миграции БД (появятся вместе со слоем данных) |
| `make up` / `make down` | Docker Compose (появится позже) |
| `make types`, `make backup` | пока заглушки |

## Документация

- [Оглавление](docs/README.md)
- [Требования (PRD)](docs/prd/README.md) и [исходное ТЗ](docs/spec/README.md)
- [План](docs/plan/README.md) и [реализация](docs/implementation/README.md)
- [API Keitaro](docs/keitaro-api/README.md)
