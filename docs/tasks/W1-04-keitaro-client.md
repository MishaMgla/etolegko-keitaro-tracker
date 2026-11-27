# W1-04 Клиент Keitaro

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | M |
| Требования PRD | OBS-3, QA-3, NFR-4 |
| Задачи техплана | T1.6 |

## Контекст

Тонкий async-клиент над `admin_api/v1` с точной классификацией ошибок: от неё зависит, отправит ли публикация повтор и вернёт ли создание `may_exist`. Ответы парсятся по реальным ответам эмулятора (фикстуры).

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/04-keitaro-client-and-fake.md` — «KeitaroClient», «Payload'ы», «Ошибки»
- `docs/keitaro-api/payloads.md`, `docs/keitaro-api/fixtures/README.md`
- `backend/app/keitaro/*.py` (контракт волны 0)

## Цель

Все методы клиента реализованы, ошибки httpx и HTTP-коды переводятся в классы с правильным `may_have_applied`, каждый вызов логируется и пишет `meta.last_keitaro_call`.

## Владеет

```owned
backend/app/keitaro/client.py
backend/tests/contract/test_client_fixtures.py
backend/tests/contract/__init__.py
backend/tests/unit/test_keitaro_errors.py
```

- `backend/app/keitaro/client.py` (тела методов; сигнатуры не менять)
- `backend/tests/contract/test_client_fixtures.py`, `backend/tests/unit/test_keitaro_errors.py`

## Контракт

Сигнатуры методов и классов ошибок — из волны 0. Внешний наблюдатель вызова: `on_call(method, path_template, status, duration_ms, error)` — длительность в **миллисекундах**; перевод в секунды для метрики — в наблюдателе по умолчанию — колбэк, который передаётся в конструктор (по умолчанию пишет лог, `meta.last_keitaro_call` через `app.queries.set_meta` в отдельной короткой `write_tx` и вызывает `metrics.observe_keitaro_call` — заглушка до W2-08).

## План

- [x] 1. Фикстуры уже в `tests/fixtures/keitaro/` (W0-04).
- [x] 2. Конструктор: `httpx.AsyncClient(base_url, headers={Api-Key, Accept}, timeout=Timeout(t, connect=5))`; прокидывание `X-Request-ID` из `structlog.contextvars`.
- [x] 3. Общий `_request(method, path, path_template, json=None)`: повтор один раз только для GET при `ConnectError`/`ConnectTimeout`; маппинг исключений и кодов по таблице; разбор `{"error": ...}`; извлечение `offer_id` из «offer N does not exist».
- [x] 4. Все методы с парсингом в схемы (`extra="ignore"`), payload'ы — точно как в `payloads.md`.
- [x] 5. Колбэк `on_call`, тела ошибок — через `sanitize`.
- [x] 6. Тесты, `verify`.

## Тесты

`tests/contract/test_client_fixtures.py` (respx отдаёт фикстуры):
- по тесту на каждый метод: правильный метод/путь/заголовки; ответ распарсен; поля, которые использует обёртка, совпадают со значениями фикстуры.
- `test_create_stream_payload_flow1` и `..._flow2` — тело запроса совпадает с `payloads.md` байт в байт (после сортировки ключей).
- `test_replace_offers_payload` — `PUT /streams/{id}` с `{"offers":[{"offer_id","share","state"}]}`.
- `test_request_id_forwarded` — при `bind_contextvars(request_id="r1")` заголовок `X-Request-ID: r1`.
- `test_on_call_invoked` — колбэк получает `path_template="/streams/{id}"`, статус и длительность.

`tests/unit/test_keitaro_errors.py` (параметризовано, `respx`/`httpx.MockTransport`):
- 401 → `KeitaroAuthError`; 404 → `KeitaroNotFound`; 406 с текстом про оффер 18002 → `KeitaroValidationError(offer_id=18002)`; 500 → `KeitaroServerError`; невалидный JSON → `KeitaroProtocolError`.
- `ConnectError`, `ConnectTimeout`, `PoolTimeout` → `KeitaroUnavailable`, `may_have_applied=False`.
- `ReadTimeout`, `WriteTimeout` → `KeitaroTimeout`; `ReadError`, `RemoteProtocolError` → `KeitaroTransportError`; для POST/PUT `may_have_applied=True`, для GET `False`.
- 5xx и `KeitaroProtocolError` на PUT → `may_have_applied=True`.
- `test_get_retried_once_on_connect_error` — первый ConnectError, второй 200 → успех, 2 вызова.
- `test_put_never_retried` — ConnectError на PUT → 1 вызов, ошибка.
- `test_error_body_passed_to_sanitize` — тело ошибки 406 передаётся в `app.logging.sanitize` до логирования (проверка вызова через `monkeypatch`; само маскирование по значению проверяет W4-07).

## verify

```bash verify
(cd backend && uv run pytest tests/contract/test_client_fixtures.py tests/unit/test_keitaro_errors.py tests/test_app_contracts.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Изменяющие запросы не повторяются ни при какой ошибке.
- [x] Ни один тест не обращается к сети (pytest-socket не отключён).

## Блокеры

_(пусто)_

## Журнал

итерация 1: реализован клиент (`_request`, все методы, наблюдатель по умолчанию), написаны контрактные тесты и тесты ошибок, `verify` и весь набор бэкенда (588) проходят; дальше — приёмка.
