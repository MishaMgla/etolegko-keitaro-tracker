# Технический план имплементации

Переводит [PRD](../prd/prd.md) в конкретные модули, схемы, задачи и тесты. Если план расходится с PRD, прав PRD: план нужно поправить.

## Как пользоваться

- Перед задачей открой: этот README → файл своего этапа → нужные справочники ниже. Целиком всё не читай.
- У каждой задачи есть ID (`T2.3`). В коммитах указывай ID задачи и требований PRD: `feat(editor): fetch merge [T2.5, ED-4]`.
- Задача закрыта, когда выполнен её DoD (Definition of Done) и CI зелёный.

## Справочники

| Файл | Что внутри |
|---|---|
| [00-conventions.md](00-conventions.md) | Инструменты и версии, стиль кода, git, команды, переменные окружения |
| [01-repo-layout.md](01-repo-layout.md) | Полное дерево репозитория и назначение модулей |
| [02-data-model.md](02-data-model.md) | Таблицы SQLite: колонки, типы, ограничения, индексы; миграции |
| [03-backend-api.md](03-backend-api.md) | Эндпоинты нашего API: запросы, ответы, коды ошибок |
| [04-keitaro-client-and-fake.md](04-keitaro-client-and-fake.md) | Клиент Keitaro, иерархия ошибок, fake Keitaro и инъекция сбоев |
| [05-editor-engine.md](05-editor-engine.md) | Сервисный слой редактора: слияние, действия, Push, восстановление, блокировки |
| [06-frontend.md](06-frontend.md) | Страницы, компоненты, состояние, API-клиент, логгер |
| [07-observability.md](07-observability.md) | Реализация логов, санитайзера, метрик, приёма ошибок фронта |

## Этапы

| Этап | Файл | Статус |
|---|---|---|
| 1. Фундамент | [stage-1-foundation.md](stage-1-foundation.md) | |
| 2. Создаватор, доли, Fetch | [stage-2-creator-fetch.md](stage-2-creator-fetch.md) | |
| 3. Редактор: локальные действия | [stage-3-editor-local.md](stage-3-editor-local.md) | |
| 4. Публикация | [stage-4-push.md](stage-4-push.md) | |
| 5. Наблюдаемость P1–P2 | [stage-5-observability.md](stage-5-observability.md) | |
| 6. Качество и сдача | [stage-6-quality-release.md](stage-6-quality-release.md) | |

[test-matrix.md](test-matrix.md) — трассировка «требование PRD → тесты». По ней видно, что ничего не забыто.

## Ревью

Ревью плана Codex лежат в [reviews/](reviews/).

## История

- **Ревью основы (Codex, 6/10)** — принято: два движка (BEGIN / BEGIN IMMEDIATE) и короткие сессии без открытых транзакций во время HTTP; `disabled` из Keitaro перекрывает оба слоя, Remove только для активных, Cancel удаляет `none` до копирования базы; таблица исходов Push по фазам, Fetch разрешает брошенную публикацию, `confirm` по `WHERE status='pending'`; проверка сырого ответа (дубли, schema, state) до сравнения множеств; SH-6 независимо от цвета, выровненные доли переживают Fetch; блокировка кампании в Create после получения ID; `get_campaign` для неизвестной кампании; расширенная классификация ошибок httpx, `may_exist` для всех неоднозначных исходов Create, допущение об идемпотентности PUT; перечитывание карточки после ошибки, `last_push_error` из БД, `stale` в списке; 502 в `error_events`, без серверного схлопывания; Origin всегда, один слой proxy headers; кнопка «Обновить каталог»; URL fake по профилю; режимы fake `close_connection`, `status_406_offer`; бэкап через Online Backup API; NOT NULL и именованные CHECK, `UTCDateTime` без assert; генерация TS-типов из OpenAPI вместо снимка.
