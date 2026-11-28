# W2-02 Представления CampaignView / StreamView

| | |
|---|---|
| Статус | in_progress |
| Волна | 2 |
| Сложность | M |
| Требования PRD | ED-2, ED-12 (данные), ED-14, ED-15, ED-16, SH-6 (флаг) |
| Задачи техплана | T2.6 |

## Контекст

Фронт рисует карточку кампании только по данным из `CampaignView`/`StreamView`. Здесь из таблиц собираются все флаги: «жёлтый», число изменений, изменённые доли, неверная сумма, только чтение, состояние публикации, последняя ошибка публикации.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/03-backend-api.md` — «Модели ответа»
- `docs/implementation/05-editor-engine.md` — `services/views.py`
- `docs/plan/features.md` — «Понятия»
- `backend/app/services/views.py`, `backend/app/api/schemas.py`, `backend/app/queries.py`, `backend/tests/factories.py`

## Цель

`campaign_view(s, id)` и `stream_view(s, id)` возвращают корректные модели для любых состояний данных.

## Владеет

```owned
backend/app/services/views.py
backend/tests/integration/test_views.py
```

- `backend/app/services/views.py`
- `backend/tests/integration/test_views.py`

## Контракт

Сигнатуры из W0-03: `async campaign_view(session, campaign_id) -> CampaignView`, `async stream_view(session, stream_id) -> StreamView`. Модели — из `app/api/schemas.py` без изменений. Чтение — только через `read_session`.

## План

- [x] 1. `stream_view`: `is_offer_stream` (`schema == "landings"`), строки `OfferRow` по `sort_order` с `changed.{membership,pin,share}` и `in_catalog`; не офферный поток → `offers: []`.
- [x] 2. Флаги: `dirty`, `changes_count` (членство или pin), `shares_changed`, `share_sum_invalid` (активные есть, сумма ≠ 100, независимо от `dirty`), `active_share_sum`, `normalize_pending`, `readonly_reason` (`deleted_in_keitaro` / `campaign_deleted` / `has_duplicates` / `invalid_remote_state`).
- [x] 3. `push`: есть `pending` → `{status:"pending", outcome_unknown, settling_until, started_at}`; `outcome_unknown` также `true`, если `pending`, а ID нет в `campaign_locks.in_flight_pushes`; `settling_until = ambiguous_at + PUSH_SETTLE_SECONDS`.
- [x] 4. `last_push_error` из `queries.latest_push_error`.
- [x] 5. `campaign_view` — кампания + потоки по `position`.
- [x] 6. Тесты, `verify`.

## Тесты

`tests/integration/test_views.py` (данные — через фабрики):
- не офферный поток → `is_offer_stream=False`, `offers=[]`;
- впервые импортированный пустой `landings` → `is_offer_stream=True`, `offers=[]`;
- белый поток → `dirty=False`, `changes_count=0`;
- Add (строка `active/none`) в поток из 3 → `dirty`, `changes_count=1`, у трёх строк `changed.share=True`;
- только pin → `changes_count=1`, `shares_changed=False`;
- после «Выровнять» без изменений членства → `dirty`, `changes_count=0`, `shares_changed=True`, `normalize_pending=True`;
- сумма 90 в белом потоке → `share_sum_invalid=True`; в жёлтом — тоже;
- пустой офферный поток → `share_sum_invalid=False`;
- каждое значение `readonly_reason`;
- `pending`, ID в `in_flight_pushes` → `outcome_unknown=False`; ID нет → `True`; `settling_until` рассчитан;
- последняя `failed` с `error_context.offer_id` → `last_push_error.offer_id`; после неё `confirmed` → `None`;
- `in_catalog=False` для оффера, которого нет в кэше.

## verify

```bash verify
(cd backend && uv run pytest tests/integration/test_views.py -q)
(cd backend && uv run ruff check app tests && uv run mypy app)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Модуль не вызывает Keitaro и не пишет в БД.

## Блокеры

_(пусто)_

## Журнал

итерация 1: пункт 1 — `stream_view` со строками офферов (имя — снимок из привязки, страны и `in_catalog` из кэша; нет потока → 404), тесты; дальше — флаги
итерация 1: пункт 2 — флаги потока и `readonly_reason` (приоритет: `campaign_deleted` → `deleted_in_keitaro` → `has_duplicates` → `invalid_remote_state`; у не офферного потока флаги по привязкам нейтральны), тесты; дальше — `push` и `last_push_error`
итерация 1: пункт 3 — `push` (`in_flight_pushes` снимается и до чтения БД, и после: завершившаяся во время чтения публикация не выглядит брошенной), тесты; дальше — `last_push_error`
итерация 1: пункт 4 — `last_push_error` из `queries.latest_push_error`; без `error_code`/`error_detail` в записи подставляются код по статусу и текст по коду, тесты; дальше — `campaign_view`
итерация 1: пункт 5 — `campaign_view` (все потоки по `position`, включая удалённые; нет кампании → 404), тесты на отсутствие записей и вызовов Keitaro; дальше — полный прогон и `verify`
итерация 1: пункт 6 — `verify` прошёл (56 тестов), `ruff format --check` чист, весь backend — 1057 тестов; критерии приёмки отмечены; дальше — ревью
