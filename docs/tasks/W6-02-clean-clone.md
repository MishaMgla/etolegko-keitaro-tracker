# W6-02 Приёмка с чистого клона

| | |
|---|---|
| Статус | done |
| Волна | 6 (оркестратор, по одной) |
| Сложность | M |
| Требования PRD | SUB-3, SUB-4, NFR-2 |
| Задачи техплана | T6.7 |

## Контекст

Проходим путь проверяющего: новый каталог, клон, запуск двумя способами, замер времени. Найденные шероховатости исправляются сразу.

**Прочитай перед началом:**
- `README.md`
- `docs/prd/prd.md` — раздел 8

## Цель

Оба способа запуска работают на чистом клоне за ≤ 5 минут (без установки инструментов и скачивания образов).

## Владеет

```owned
**
```

- `**` — задача оркестратора; любые файлы по итогам, каждое исправление отдельным коммитом

- протокол в этой карточке (раздел «Журнал»)
- исправления в любых файлах по итогам (каждое — отдельный коммит, при необходимости — ревью sol)

## План

- [x] 1. `git clone` в новый каталог → `cp .env.example .env` + ключ (оркестратор вписывает сам, ключ не попадает в протокол) → `docker compose up` → UI, `/health/ready`; замер времени.
- [x] 2. Тот же клон, профиль `fake` (`KEITARO_PROFILE=fake docker compose --profile fake up`) → сценарий 1 руками.
- [x] 3. Локальный запуск без Docker по README; замер.
- [x] 4. `make migrate` на пустом каталоге данных, `alembic downgrade base && upgrade head`.
- [x] 5. Исправить найденное, повторить.

## verify

```bash verify
tmp="$(mktemp -d)"; trap '(cd "$tmp/c" 2>/dev/null && docker compose --profile fake down -v >/dev/null 2>&1); rm -rf "$tmp"' EXIT
git clone -q "$(git rev-parse --show-toplevel)" "$tmp/c"
(cd "$tmp/c" && cp .env.example .env && sed -i 's/^KEITARO_PROFILE=.*/KEITARO_PROFILE=fake/; s/^KEITARO_API_KEY=.*/KEITARO_API_KEY=fake-local-key/' .env && docker compose --profile fake up -d --build --wait && curl -fsS "http://127.0.0.1:${APP_PORT:-8080}/health/ready")
```

## Критерии приёмки

- [x] Протокол: команды, время, результат каждого шага.
- [x] Оба способа запуска работают без правок README после исправлений.
- [x] Время запуска в пределах NFR-2.

## Блокеры

_(пусто)_

## Журнал

Протокол 2026-11-28, чистый клон, SHA 6dabbde; образы и пакеты уже были в локальном кэше.

| Шаг | Результат | Время |
|---|---|---|
| `docker compose up -d --build --wait`, профиль fake | `/health/ready` ok, 170 офферов, кампания создана | 20 с |
| `make backup DOCKER=1`, копирование на хост, восстановление по README | после восстановления кампания на месте, `/health/ready` ok | — |
| `make setup` | все пакеты | 16 с |
| `make migrate`, `make dev` | бэкенд, фронт и fake отвечают, кампания создана через прокси Vite, ошибок в логе нет | 23 с вместе с setup |
| `alembic downgrade base`, `upgrade head`, `current` | `0001_initial (head)` | — |
| `make backup` локально | файл в `backups/` | — |
| `.env` из примера + ключ, `docker compose up -d --build --wait`, эмулятор | `/health/ready` ok, 170 офферов | 17 с |

Исправлений README не потребовалось. NFR-2 (≤ 5 минут) выполнен.
