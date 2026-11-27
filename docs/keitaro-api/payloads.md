# Формат кампании и потоков

> Статус: ✅ **проверено на эмуляторе 2026-11-27**: создана тестовая кампания и два потока, офферы изменены через PUT, кампания удалена.

## Кампания — `POST /campaigns`

Запрос (обязательно только `name`; `alias` эмулятор генерирует сам, хотя официальная спецификация требует его):

```json
{"name": "My campaign", "domain_id": 1813, "group_id": 10332, "traffic_source_id": 836, "type": "position", "state": "active"}
```

Ответ (сокращённо):

```json
{"id": 647, "alias": "364899be", "name": "My campaign", "type": "position", "state": "active",
 "group_id": 10332, "traffic_source_id": 836, "domain_id": 1813,
 "domain": "https://kt-emulator.test/", "group": "FORTESTS",
 "cost_type": "CPC", "cost_value": 0, "cost_currency": "USD", "token": "...", "position": 9999,
 "created_at": "2026-11-27 07:59:51", "updated_at": "..."}
```

URL кампании = `domain` + `alias` → `https://kt-emulator.test/364899be`.

## Flow 1 — гео → Google — `POST /streams`

```json
{"campaign_id": 647, "name": "Flow 1", "type": "regular", "position": 1,
 "schema": "redirect", "action_type": "http", "action_payload": "https://google.com",
 "filters": [{"name": "country", "mode": "accept", "payload": ["AU"]}]}
```

В ответе у фильтра появляются `id`, `stream_id`, `oid`. Значение `payload` — массив, поэтому несколько стран работают.

## Flow 2 — офферы — `POST /streams`

```json
{"campaign_id": 647, "name": "Flow 2", "type": "regular", "position": 2,
 "schema": "landings", "action_type": "http",
 "offers": [{"offer_id": 18001, "share": 100, "state": "active"}]}
```

Привязка оффера в ответе: `{"id": 1867, "stream_id": 1174, "offer_id": 18001, "state": "active", "share": 100, "created_at": ..., "updated_at": ...}`.

## Потоки кампании — `GET /campaigns/{id}/streams`

Массив полных объектов `Stream`: `id, name, position, state, type, schema, action_type, action_payload, filters[], landings[], offers[], weight, collect_clicks, ...`.

## Изменение офферов — `PUT /streams/{id}`

- Тело `{"offers": [...]}` **заменяет список целиком**. Офферы, которых нет в новом списке, удаляются. У оставшихся сохраняется `id` привязки. Остальные поля потока не трогаются.
- `share` — **целое** число.
- ⚠️ **Эмулятор не проверяет сумму долей**: `50 + 40 = 90` принимается. Сумму 100 гарантирует наша обёртка.
- Пустой список `{"offers": []}` принимается.
- Несуществующий оффер → `406 {"error":"offers: offer 99999999 does not exist"}`.
- `state` оффера в потоке: только `active` или `disabled` (✅ проверено 2026-11-27). Отключённый оффер хранится со своей долей. Другое значение → `406 {"error":"offer.state: 'weird' is not one of ['active', 'disabled']"}`.
- Реальные ответы целиком — в [fixtures/](fixtures/README.md).

## Ошибки и удаление

- Формат ошибки: `{"error": "<текст>"}`. Встречались коды 401, 404 (`Campaign not found`) и 406 (валидация).
- `DELETE /campaigns/{id}` → 200 и объект кампании. После этого кампании нет ни в списке, ни в `GET /campaigns/{id}/streams` (404).
