# Формат кампании и потоков

> Статус: **гипотеза**. Поля взяты из документации настоящего Keitaro Admin API v1, на эмуляторе ещё не проверены.
> После проверки помечай поле ✅ и записывай реальный ответ.

## Кампания (POST /campaigns)

```json
{
  "name": "My campaign",
  "domain_id": 1,
  "group_id": 1,
  "traffic_source_id": 1,
  "type": "position",
  "state": "active",
  "cost_type": "CPC",
  "cost_value": 0,
  "cost_currency": "USD",
  "cost_auto": true
}
```

- `type: "position"` — ротация потоков «По позиции» (как на скриншоте 02). Альтернатива — `"weight"`.
- `alias` (идентификатор вроде `wVqN1R`) Keitaro, скорее всего, сгенерирует сам.

## Flow 1 — гео → Google

```json
{
  "campaign_id": 123,
  "name": "Flow 1",
  "type": "regular",
  "position": 1,
  "state": "active",
  "schema": "redirect",
  "action_type": "http",
  "action_payload": "https://google.com",
  "filters": [
    {"name": "country", "mode": "accept", "payload": ["AU"]}
  ]
}
```

## Flow 2 — офферы

```json
{
  "campaign_id": 123,
  "name": "Flow 2",
  "type": "regular",
  "position": 2,
  "state": "active",
  "schema": "landings",
  "offers": [
    {"offer_id": 3749, "share": 100, "state": "active"}
  ]
}
```

- В настоящем Keitaro офферы без лендингов задаются схемой `landings` с пустым списком `landings`. Проверить, что ждёт эмулятор.
- Сумма `share` активных офферов должна быть 100.

## Что проверить первым делом

1. Ответ `GET /campaigns`, `GET /campaigns/{id}/streams` на существующих кампаниях — это лучший образец формата.
2. Ответы `GET /offers`, `/groups`, `/domains`, `/traffic_sources`: поля, объём, есть ли FORTESTS / `in.posdk.xyz`.
3. Как эмулятор валидирует потоки: ошибки при неверной схеме или сумме долей не равной 100.
4. Значения `switch`.
