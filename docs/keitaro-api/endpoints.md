# Эндпоинты эмулятора

Все пути относительно `/admin_api/v1`, заголовок `Api-Key` обязателен.

## Кампании

| Метод | Путь | Используем для |
|---|---|---|
| GET | `/campaigns?offset=&limit=&account_id=` | Список кампаний в редакторе |
| POST | `/campaigns` | Создаватор: шаг 1 |
| GET | `/campaigns/{id}` | Карточка кампании в редакторе |
| PUT | `/campaigns/{id}` | Пока не нужен |
| DELETE | `/campaigns/{id}` | Откат, если создание потоков упало; уборка тестовых кампаний |
| POST | `/campaigns/{id}/{switch}` | Включение/выключение (`switch` — вероятно `enable`/`disable`, проверить) |
| GET | `/campaigns/{id}/streams` | Потоки кампании в редакторе |

## Потоки

| Метод | Путь | Используем для |
|---|---|---|
| POST | `/streams` | Создаватор: Flow 1 и Flow 2 |
| GET | `/streams/{id}` | Перечитать поток после изменения |
| PUT | `/streams/{id}` | Редактор: сохранить новый список офферов и долей |
| DELETE | `/streams/{id}` | Откат |
| POST | `/streams/{id}/{switch}` | Пока не нужен |

## Справочники (только чтение)

| Метод | Путь | Используем для |
|---|---|---|
| GET | `/offers` | Автокомплит офферов (пагинации в OpenAPI нет — кэшируем) |
| GET | `/offers/{id}` | Проверка оффера перед созданием |
| GET | `/groups?type=` | Выбор группы (`type=campaigns`, проверить) |
| GET | `/domains` | Выбор домена |
| GET | `/traffic_sources` | Выбор источника |

## Служебные (не `/admin_api`)

- `GET /admin/requests?account_id=&via=&limit=` — журнал своих API-вызовов. Удобно для отладки.
- `GET /admin/accounts`, `POST /admin/accounts` — аккаунты. Параметр `account_id` есть и у списка кампаний; разобраться, нужен ли он нам.
- `/admin/session`, `/admin/github/*` — вход в UI, обёртке не нужны.
