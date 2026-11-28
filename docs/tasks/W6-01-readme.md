# W6-01 Финальный README

| | |
|---|---|
| Статус | todo |
| Волна | 6 (оркестратор, по одной) |
| Сложность | M |
| Требования PRD | SUB-2 |
| Задачи техплана | T6.6 |

## Контекст

README — первое, что увидит проверяющий. ТЗ прямо требует «понятный README для миграций и запуска».

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/prd/prd.md` — SUB-2, раздел 9 (риски), «Не входит»
- `docs/plan/open-questions.md` (принятые решения)
- `docs/implementation/00-conventions.md` (команды и переменные)

**Замечание приёмки волны 3:** `make setup` не скачивает браузер Playwright — в README перед `make e2e` нужен шаг `cd e2e && npx playwright install chromium`.

## Цель

README отвечает на все вопросы проверяющего без чтения `docs/`.

## Владеет

```owned
README.md
docs/assets/screenshots/**
```

- `README.md`
- `docs/assets/screenshots/*.png` (скриншоты UI: создаватор, карточка с жёлтым потоком, «Система»)

## План

- [ ] 1. Что это: две части ТЗ, скриншоты.
- [ ] 2. Быстрый старт: Docker (`cp .env.example .env`, ключ, `docker compose up`), локально (`make setup`, `make migrate`, `make dev`), профили `emulator` и `fake`.
- [ ] 3. Миграции: автоматически при старте, вручную `make migrate`, откат `alembic downgrade`.
- [ ] 4. Переменные окружения — таблица.
- [ ] 5. Тесты: `make test`, `make e2e`, `make coverage`, `make perf`.
- [ ] 6. Архитектура в двух словах + ссылки на `docs/` (PRD, техплан).
- [ ] 7. Принятые решения и ограничения: черновик и база; settle и повтор того же снимка; гонка между GET и PUT; SQLite и один процесс; один пользователь; локальный доступ (порт на `127.0.0.1`, Origin); Prometheus/Grafana не поднимаем, есть `/metrics`.
- [ ] 8. Бэкап и восстановление.
- [ ] 9. Проверка: каждую команду из README выполнить на чистом клоне (вместе с W6-02).

## verify

```bash verify
test -s README.md
grep -q "docker compose up" README.md && grep -q "make migrate" README.md && grep -q "KEITARO_API_KEY" README.md && grep -q "make backup" README.md
```

## Критерии приёмки

- [ ] Все разделы плана присутствуют.
- [ ] Каждая команда README выполнена на чистом клоне и работает.
- [ ] Нет ключа и персональных данных.

## Блокеры

_(пусто)_

## Журнал

_(пусто)_
