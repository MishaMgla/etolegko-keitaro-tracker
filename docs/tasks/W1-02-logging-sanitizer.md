# W1-02 Логирование и санитайзер

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | M |
| Требования PRD | OBS-1, OBS-4, OBS-10, NFR-5 |
| Задачи техплана | T1.4, T5.3 |

## Контекст

Все логи — structlog; ни один секрет (ключ Keitaro, DSN) не должен попасть ни в один приёмник. Санитайзер — одна функция, которую потом используют обработчики ошибок, запись `error_events`, ответы API и Sentry.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/07-observability.md` — разделы `app/logging.py` и «Санитайзер»
- `backend/app/logging.py` (контракт волны 0)

## Цель

`configure_logging(settings)` настраивает консольный или JSON-вывод и файл; `sanitize(value)` вырезает секреты по ключам, по значению и из URL, в том числе из трейсбеков.

## Владеет

```owned
backend/app/logging.py
backend/tests/unit/test_sanitizer.py
backend/tests/integration/test_logging_output.py
```

- `backend/app/logging.py`
- `backend/tests/unit/test_sanitizer.py`, `backend/tests/integration/test_logging_output.py`

## Контракт

Не меняются: `configure_logging(settings) -> None`, `sanitize(value: T) -> T`, `get_logger(name: str | None = None)`. Дополнительно (внутреннее): `sanitize_event(event, hint)` для Sentry (используется в W3-05).

## План

- [x] 1. Процессоры structlog: `merge_contextvars`, `add_log_level`, `TimeStamper(iso, utc)`, `format_exc_info`, `sanitize_processor`, рендерер по `LOG_FORMAT`.
- [x] 2. stdlib → structlog через `ProcessorFormatter`; `sqlalchemy.engine` и `httpx` на WARNING.
- [x] 3. Файл `data/<profile>/logs/app.log`, `RotatingFileHandler(10 МБ × 5)`, JSON, если `LOG_FILE_ENABLED`.
- [x] 4. `sanitize`: рекурсивно dict/list/tuple; ключи по правилам `07-observability.md`; вырезание `settings.secret_values` из строк; обрезка query у URL.
- [x] 5. Тесты, `verify`.

## Тесты

`tests/unit/test_sanitizer.py`:
- `test_keys_masked` — `{"Api-Key": "x", "nested": {"token": "y", "items": [{"password": "z"}]}}` → все значения `***`, структура сохранена.
- `test_value_masked_inside_string` — при секрете `test-key-12345`: `"error: bad key test-key-12345 here"` → `"error: bad key *** here"`.
- `test_url_query_dropped` — `"https://h/p?api_key=1&x=2"` → `"https://h/p"`.
- `test_non_secret_untouched` — числа, None, обычные строки не меняются; `keitaro_status` не маскируется (слово `key` в составе служебных имён учитывается по правилам документа — зафиксировать список исключений тестом).
- `test_does_not_mutate_input` — исходный dict не изменён.

`tests/integration/test_logging_output.py`:
- `test_json_line_valid` — `LOG_FORMAT=json`, `logger.info("x", a=1)` → строка stdout — валидный JSON с `event`, `level`, `timestamp`, `a`.
- `test_contextvars_request_id` — `bind_contextvars(request_id="r1")` → поле в выводе.
- `test_secret_not_in_stdout_traceback` — исключение с секретом в сообщении, `logger.exception(...)` → секрета нет в stdout, трейсбек есть.
- `test_secret_not_in_file` — то же для файла логов.
- `test_stdlib_logs_routed` — `logging.getLogger("uvicorn.error").error("boom")` → строка в формате structlog.
- `test_file_rotation` (OBS-10) — лимит файла 1 КБ в настройках теста, 50 событий → появляется `app.log.1`; каждая строка обоих файлов — валидный JSON.

## verify

```bash verify
(cd backend && uv run pytest tests/unit/test_sanitizer.py tests/integration/test_logging_output.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Санитайзер выполняется **после** форматирования исключения (трейсбек проходит через него).
- [x] Нет порога длины для секретов по значению.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: цепочка процессоров (`format_exc_info` → `sanitize_processor` → рендерер), тесты формата; дальше — stdlib через `ProcessorFormatter`.
- итерация 1: stdlib и structlog пишут через `ProcessorFormatter` в общий обработчик корневого логгера; `uvicorn.access` тоже на WARNING (в нём путь с query, access-лог пишет middleware W1-03); дальше — файл логов.
- итерация 1: файл `app.log` с ротацией, создаётся при первой записи; лимит — константа `LOG_FILE_MAX_BYTES` (поля в `Settings` нет, тест подменяет её); дальше — санитайзер.
- итерация 1: санитайзер (ключи, значения из настроек `configure_logging`, query у URL, объекты через `repr`/`str`) и `sanitize_event`; исключений из правила «имя содержит key/token/secret» нет — зафиксировано тестом; чинил нестабильный тест ротации; дальше — тесты утечки в stdout и файл, `verify`.
- итерация 1: тесты утечки секрета в stdout и файл (с трейсбеками), `verify` и весь набор тестов бэкенда проходят; задача готова.
