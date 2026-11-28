# W4-06 Бэкап и восстановление

| | |
|---|---|
| Статус | in_progress |
| Волна | 4 |
| Сложность | S |
| Требования PRD | NFR-12 |
| Задачи техплана | T6.5 |

## Контекст

Черновики, архив и pin есть только у нас — их потеря необратима. Бэкап делается через SQLite Online Backup API: корректно при работающем бэкенде в режиме WAL (простое копирование файла может потерять данные).

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/stage-6-quality-release.md` — T6.5
- `backend/app/config.py` (пути БД), `Makefile`

## Цель

`make backup` делает консистентную копию; восстановление из неё возвращает все локальные данные.

## Владеет

```owned
scripts/backup.py
Makefile
backend/tests/integration/test_backup.py
backend/Dockerfile
```

- `scripts/backup.py`, цель `backup` в `Makefile`
- `backend/tests/integration/test_backup.py`

## План

- [x] 1. `scripts/backup.py [--profile P] [--out DIR]`: путь БД из `Settings`, `sqlite3.connect(src).backup(dst)`, имя `backups/<profile>-<YYYYMMDD-HHMMSS>.db`, вывод пути; ошибка, если БД нет.
- [x] 2. `backend/Dockerfile` копирует `scripts/backup.py` в образ (`/app/scripts/backup.py`). Цель `make backup` (в Docker — через `docker compose exec backend python /app/scripts/backup.py`, локально — напрямую; описать оба в справке скрипта).
- [x] 3. Тест, `verify`.
- [ ] 90. **Решение блокера (оркестратор).** `docker-compose.yml` получит `build.additional_contexts: {scripts: ./scripts}` — эту правку оркестратор вносит сам при слиянии волны. В `backend/Dockerfile` пиши `COPY --from=scripts backup.py ./scripts/backup.py` в стадии builder. `make backup` (локально: из `backend/` с `.env`, копии в `backups/` в корне; `make backup DOCKER=1`: `docker compose exec backend python /app/scripts/backup.py --out /app/data/backups`), `PROFILE=` передаётся в `--profile`. Тест перепиши по разделу «Тесты» (приложение с lifespan, черновик, архив, pin, `pending`, backup во время открытой `read_session`, чтение копии отдельным процессом); проверки WAL и отсутствующей базы сохрани. Соединения SQLite в скрипте закрывай явно (`with sqlite3.connect` их не закрывает).

## Тесты

`tests/integration/test_backup.py`: приложение запущено (lifespan), в БД — черновик (Add), архивная строка, pin и `pending` публикация; во время открытой `read_session` выполняется backup → **отдельный процесс** (`subprocess.run([sys.executable, "-c", …])`) поднимает приложение на копии в другом `DATA_DIR` и печатает JSON `GET /api/campaigns/{id}` через ASGI-клиент → те же строки, pin, `push.outcome_unknown=true`.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_backup.py -q)
(cd backend && uv run ruff check ../scripts/backup.py app tests && uv run ruff format --check ../scripts/backup.py app tests && uv run mypy app tests)
```

## Критерии приёмки

- [ ] Тест существует и проходит.
- [ ] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [ ] Бэкап не останавливает работающее приложение.

## Блокеры

_(пусто)_ — решено оркестратором, см. пункт 90.

## Журнал

- итерация 1: реализован SQLite backup и тест WAL и отсутствующей базы; дальше — исправить контекст Docker-сборки и выполнить пункты 2–3.

- итерация 1: подключены Docker и make backup, добавлен тест восстановления; дальше — запуск verify вне песочницы.
- итерация 2: восстановлен исходный адрес Keitaro в отдельном процессе теста; дальше — verify вне песочницы после таймаута интеграционного теста.
