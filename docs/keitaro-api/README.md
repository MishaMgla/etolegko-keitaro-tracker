# API Keitaro / эмулятора

| Страница | Что внутри |
|---|---|
| [endpoints.md](endpoints.md) | Эндпоинты эмулятора и как мы их используем |
| [payloads.md](payloads.md) | ✅ Проверенные на эмуляторе форматы кампании и потоков, поведение PUT, ошибки |
| [fixtures/](fixtures/README.md) | Реальные ответы эмулятора целиком — для контрактных тестов и fake Keitaro |
| [catalog.md](catalog.md) | Содержимое справочников эмулятора: домен, группа, источник, офферы |
| [emulator-openapi.json](emulator-openapi.json) | Что **реализовано** в эмуляторе. Снимок `GET https://keitaro-for-tests.etolegko.com/openapi.json` (2026-11-27) |
| [keitaro-official-openapi.json](keitaro-official-openapi.json) | Официальная спецификация Keitaro Admin API v1, полная (87 путей, 263 КБ). Снимок `https://admin-api.docs.keitaro.io/openapi.json` (2026-11-27). Большой файл: искать в нём через `jq`/`grep`, целиком не читать |

## Главное

- База: `https://keitaro-for-tests.etolegko.com/admin_api/v1`. Авторизация — заголовок `Api-Key`, ключ лежит в `.env` (`KEITARO_API_KEY`). Без ключа API отвечает `401 {"error":"Unauthorized"}`.
- Ссылка «Документация» в админке эмулятора ведёт на официальную документацию Keitaro: https://admin-api.docs.keitaro.io/. Эмулятор реализует только её часть: кампании, потоки и справочники для чтения. Отчётов, лендингов и прочего в эмуляторе нет.
- Справочники (офферы, группы, домены, источники) **только для чтения**.
- **Эмулятор журналирует все API-вызовы** (`GET /admin/requests`), проверяющий видит журнал. Клиент должен быть аккуратным: без лишних запросов и мусорных кампаний.
