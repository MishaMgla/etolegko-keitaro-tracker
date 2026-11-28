# W7-01 Исправления по финальному ревью: бэкенд и fake

| | |
|---|---|
| Статус | in_progress |
| Волна | 7 (исправления по финальному ревью) |
| Сложность | L |
| Требования PRD | ED-10, CR-4, CR-6, OBS-2, NFR-1, DEV-1 |
| Задачи техплана | T6.9 |

## Контекст

Финальное ревью Codex нашло в бэкенде и fake Keitaro пять ошибок и несколько пробелов в тестах.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/plan/features.md` — «Push», шаг 9; «Незавершённая публикация»
- `backend/app/services/{recovery,sync,creator,system,publisher}.py`, `fake_keitaro/fake_keitaro/{app,state,resources}.py`, `backend/tests/helpers.py`

## Цель

Пять ошибок исправлены, каждая закрыта тестом; перечисленные пробелы в тестах закрыты.

## Владеет

```owned
backend/app/**
backend/tests/**
!backend/tests/test_deploy_config.py
!backend/tests/integration/test_backup.py
fake_keitaro/**
docs/plan/features.md
```

## План

- [x] 1. **Конфликт до дедлайна запрещён и для проблемного ответа.** `recovery.resolve_from_list`: пока `read_started_at < ambiguous_at + push_settle_seconds`, ответ с проблемами `check_raw` (дубли, неверная форма, неизвестный `state`, не `landings`) даёт `settling` без записи статуса и без PUT: ранее отправленный PUT ещё может примениться. С дедлайна — прежнее `conflict` с флагом потока. 404 / отсутствие потока в списке — по-прежнему сразу. Тесты: `recover` и Fetch с дублем до дедлайна оставляют `pending`, второй Push получает отказ; после дедлайна — `conflict`. Прежние тесты приведи к правилу (сдвигом часов), в `features.md` шаг 9 уточни одной фразой.
- [ ] 2. **Удалённая кампания.** Fetch, получивший 404 по кампании, закрывает все её `pending` как `failed` / `stream_deleted` в той же транзакции (`publisher.finish(..., session=...)`), без событий `push`. Тест.
- [ ] 3. **Кампания без домена — не успех.** Создаватор: если в ответе `create_campaign` нет домена (URL построить нельзя), выполнить обычный откат и вернуть 502 с `context {campaign_id, step: "create_campaign", rolled_back}` и понятным `detail`. Fake отвечает 406 на несуществующие `domain_id`, `group_id`, `traffic_source_id` при создании кампании. Тесты на оба поведения.
- [ ] 4. **Учётные данные в адресе.** `/api/system/status` отдаёт адрес Keitaro без `user:password@`. Тест.
- [ ] 5. **ID fake не повторяются после перезапуска.** Самостоятельно запущенное приложение fake (`app = create_app(...)` на уровне модуля) сдвигает начальные ID кампаний, потоков, привязок и фильтров на величину, зависящую от времени старта (например `int(time.time())`), чтобы черновики из сохранившейся БД не прицепились к новой кампании. `create_app()` без аргумента (тесты) начинает с прежних значений; `/__fake__/reset` возвращает к началу того же экземпляра. Тесты на оба случая.
- [ ] 6. **Пробелы в тестах** (исправления кода, только если тест вскроет ошибку):
  - откат не удался **и** БД недоступна: событие в stdout с тем же `request_id` (CR-4);
  - Fetch: локально +C, в Keitaro +D → `25×4`; одно отличие по pin запускает пересчёт; контрпример с удалённым в Keitaro A плюс Cancel до Push → `B100` (ED-4, SH-2);
  - цепочка «A25 закреплён → удалён в Keitaro → Fetch → Bring back»: pin нет ни в архиве, ни после возврата (ED-7);
  - `delayed_apply`: «Проверить» до дедлайна не шлёт PUT; PUT 400/422 с ID оффера → `offer_rejected`, 422 без ID → `keitaro_error` (ED-10);
  - HTTP-тест: входной `X-Request-ID` совпадает в событии лога `keitaro_call` и в теле ошибки (OBS-2);
  - `test_nfr.py`: в lock-файлах есть Vite, TypeScript и SQLAlchemy версии 2 (NFR-1).
- [ ] 7. Прогнать `verify`, отметить критерии.

## Тесты

Перечислены в плане; располагай в существующих файлах соответствующих модулей.

## verify

```bash verify
(cd backend && uv run pytest -q -m 'not perf')
(cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests)
(cd fake_keitaro && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy fake_keitaro tests)
```

## Критерии приёмки

- [ ] Все тесты из плана существуют и проходят.
- [ ] `verify` проходит целиком.
- [ ] Изменены только файлы из «Владеет».
- [ ] [оркестратор] Ревью диффа `gpt-6.2-sol` проведено.

## Блокеры

_(пусто)_

## Журнал

итерация 1: исправил ожидание некорректного ответа, добавил тесты; дальше — пункт 2 и проверка интеграционных тестов вне песочницы.
