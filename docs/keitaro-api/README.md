# API Keitaro / эмулятора

| Страница | Что внутри |
|---|---|
| [endpoints.md](endpoints.md) | Эндпоинты эмулятора и как мы их используем |
| [payloads.md](payloads.md) | Формат кампании и потоков (гипотезы по документации настоящего Keitaro, отмечено, что проверено) |
| [emulator-openapi.json](emulator-openapi.json) | Снимок `GET https://keitaro-for-tests.etolegko.com/openapi.json` от 2026-11-27 |

## Главное

- База: `https://keitaro-for-tests.etolegko.com/admin_api/v1`
- Авторизация: заголовок `Api-Key: <ключ>`. Без него ответ `401 {"error":"Unauthorized"}`.
- Схемы тел запросов в OpenAPI свободные (`additionalProperties: true`). Точные поля нужно проверить живыми запросами и записать в [payloads.md](payloads.md).
- Справочники (офферы, группы, домены, источники) **только для чтения**: POST/PUT/DELETE на них возвращают «Catalog Is Read Only». Создаём только кампании и потоки.
- **Эмулятор журналирует все API-вызовы** (`GET /admin/requests`). Кандидат видит свои вызовы, проверяющий — все. Поведение клиента должно быть аккуратным: без лишних запросов и мусора.
