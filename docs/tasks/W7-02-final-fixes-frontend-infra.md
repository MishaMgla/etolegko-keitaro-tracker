# W7-02 Исправления по финальному ревью: фронт, e2e и инфраструктура

| | |
|---|---|
| Статус | in_progress |
| Волна | 7 (исправления по финальному ревью) |
| Сложность | L |
| Требования PRD | ED-12, CR-4, CR-6, OBS-4, NFR-5, NFR-8, SUB-2 |
| Задачи техплана | T6.9 |

## Контекст

Финальное ревью Codex нашло ошибки в кэше фронта, интерфейсе, e2e-конфигурации, nginx, бэкапе и README.

**Прочитай перед началом:**
- `AGENTS.md`
- `README.md`
- `frontend/src/api/hooks/{stream-cache,stream-action,push,campaigns}.ts`, `frontend/src/features/{editor,creator}/`
- `e2e/playwright.config.ts`, `docker-compose.e2e.yml`, `frontend/nginx.conf`, `scripts/backup.py`, `.github/workflows/ci.yml`, `backend/tests/test_deploy_config.py`

## Цель

Интерфейс не показывает устаревший черновик перед Push, тестовые действия не могут попасть в обычный стек, README соответствует коду.

## Владеет

```owned
frontend/src/api/hooks/**
frontend/src/features/**
frontend/nginx.conf
e2e/**
docker-compose.e2e.yml
scripts/backup.py
backend/tests/test_deploy_config.py
backend/tests/integration/test_backup.py
.github/workflows/ci.yml
README.md
```

## План

- [x] 1. **Запоздавший ответ мутации не затирает свежую карточку.** `useStreamAction`, `usePush`, `useRecheck`: в `onMutate` запомни `dataUpdateCount` карточек с этим потоком; если к моменту ответа карточка обновлялась (Fetch, другая мутация, перечитывание), вместо подстановки потока инвалидируй карточку (перечитывание из нашей БД). Без параллельных обновлений поведение прежнее (без лишнего GET). Тест: Add задержан, за это время Fetch положил в кэш новую карточку → после ответа Add карточка перечитана, а не затёрта.
- [x] 2. **Незавершённая публикация блокирует правки.** Пока `stream.push` не `null` (в том числе `outcome_unknown`), «Добавить», «Удалить», «Вернуть», Pin/Unpin (и в мобильном меню) и «Выровнять доли» недоступны; «История» доступна. Тесты.
- [x] 3. **Шаг сбоя создания.** Блок ошибки создаватора показывает шаг из `context.step` по-русски (`create_campaign` — «создание кампании», `create_flow_1` — «создание Flow 1», `create_flow_2` — «создание Flow 2», `save_local` — «сохранение в базе»). Тест (CR-4).
- [x] 4. **E2E не может попасть в обычный стек.** `playwright.config.ts`: `baseURL` по умолчанию `http://127.0.0.1:18080`, как у фикстур. `docker-compose.e2e.yml`: у backend `ALLOWED_ORIGINS: ""`, чтобы переменная окружения хоста не ломала тесты (проверка в `test_deploy_config.py`). `scenario-1.spec.ts`: до и после перехода в редактор сравнивай **весь** журнал `fake.calls()` (CR-6). Фикстуры и тесты не должны ждать другого.
- [x] 5. **nginx не пишет query-строку.** `log_format` без query (`$request_method $uri $server_protocol`), `access_log` этим форматом; `error_log` уровня `crit`, потому что сообщения уровня `error` содержат строку запроса целиком. Своих `proxy_set_header` в `location` не добавляй. Проверка в `test_deploy_config.py` (OBS-4).
- [x] 6. **Прерванный бэкап не похож на готовый.** `scripts/backup.py` пишет в `<имя>.db.partial` и переименовывает (`os.replace`) только после успешного копирования; при ошибке удаляет частичный файл. Тест: ошибка во время копирования не оставляет `.db`.
- [x] 7. **CI на каждый push** (NFR-8): убери фильтр веток у `push`.
- [x] 8. **README:** кампании и потоки fake Keitaro живут в памяти и после перезапуска стека пропадают (том хранит только базу обёртки; такие кампании после «Получить потоки» помечаются удалёнными); локальное восстановление — с `mkdir -p` каталога профиля и оговоркой, что при заданном `DATA_DIR` путь другой; Docker — отдельный вариант восстановления из копии на хосте (после потери тома): `docker compose run --rm --no-deps -v "$PWD/backups:/restore:ro" backend sh -c 'mkdir -p /app/data/<профиль> && cp /restore/<файл>.db …'` с удалением `-wal`/`-shm`.
- [ ] 9. Прогнать `verify`, отметить критерии.

## Тесты

Перечислены в плане; располагай в существующих тестовых файлах соответствующих компонентов.

## verify

```bash verify
(cd frontend && npx vitest run && npx tsc --noEmit && npx eslint . --max-warnings 0 && npx prettier --check .)
(cd e2e && npx tsc --noEmit)
(cd backend && uv run pytest tests/test_deploy_config.py tests/integration/test_backup.py -q)
(cd backend && uv run ruff check ../scripts/backup.py tests && uv run ruff format --check ../scripts/backup.py tests && uv run mypy app tests)
```

```bash verify-orchestrator
make e2e
```

## Критерии приёмки

- [ ] Все тесты из плана существуют и проходят.
- [ ] `verify` проходит целиком; `[оркестратор]` `make e2e` проходит.
- [x] Изменены только файлы из «Владеет».
- [ ] [оркестратор] Ревью диффа `gpt-6.2-sol` проведено.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: защитил кэш от запоздавших ответов мутаций, добавил тест Fetch и Add; дальше — блокировка правок при незавершённой публикации.

- итерация 2: заблокировал правки при незавершённой публикации и добавил этап ошибки создания; дальше — изоляция E2E.

- итерация 3: изолировал E2E, исправил логи nginx и бэкап, обновил CI и README; дальше — полный verify.

- итерация 4: проверил frontend, типы E2E, ruff и mypy; pytest завис после 18 тестов и остановлен по timeout 120; дальше — verify у раннера вне песочницы.
