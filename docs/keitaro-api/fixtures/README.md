# Фикстуры ответов эмулятора

Реальные ответы `https://keitaro-for-tests.etolegko.com/admin_api/v1`, снятые при проверке API 2026-11-27 (тестовая кампания 647 создана и удалена).
Используются как источник для контрактных тестов (QA-3) и для поведения fake Keitaro (DEV-1).

| Файл | Запрос |
|---|---|
| `campaign_create_response.json` | `POST /campaigns` (поле `token` замаскировано) |
| `stream_flow1_create_response.json` | `POST /streams` — redirect с фильтром страны |
| `stream_flow2_create_response.json` | `POST /streams` — schema landings с оффером |
| `groups.json`, `domains.json`, `traffic_sources.json` | Справочники целиком |
| `offers.json` | Полный каталог `GET /offers` (170 офферов) — сид для fake Keitaro |
| `offers_sample.json` | Первые 5 офферов — для компактных контрактных тестов |
| `errors.json` | Тела ошибок 401 / 404 / 406 |

Поведение `PUT /streams/{id}` (замена списка, сохранение `id` привязки, отсутствие проверки суммы) описано в [../payloads.md](../payloads.md). Состояние `disabled` проверено отдельно 2026-11-27 (кампания 661, создана и удалена): эмулятор принимает `active`/`disabled`, остальное — 406.
