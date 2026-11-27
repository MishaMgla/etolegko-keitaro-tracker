# Фронтенд

## Маршруты

| Путь | Страница | Описание |
|---|---|---|
| `/` | `CampaignsPage` | Список кампаний, кнопки «Создать» и «Обновить» |
| `/create` | `CreateCampaignPage` | Форма создаватора |
| `/campaigns/:id` | `CampaignPage` | Карточка: потоки и редактор |
| `/system` | `SystemPage` | Статусы и ошибки |
| `*` | `NotFound` | |

`Layout`: шапка с навигацией (Кампании · Создать · Система) и индикатором профиля (`emulator`/`fake` из `/api/system/status`), `<Toaster />` (sonner), `ErrorBoundary` вокруг `<Outlet />`.

## Компоненты shadcn

button, input, label, form, command, popover, badge, table, card, dialog, alert, alert-dialog, tooltip, skeleton, separator, sheet, dropdown-menu, sonner.

## Создаватор (`features/creator/`)

- `CreateCampaignPage` — react-hook-form + zod: `name` (trim, min 1), `geo` (min 1), `offer` (обязателен), `domain_id/group_id/traffic_source_id` (в `Collapsible` «Дополнительно», значения по умолчанию из `GET /api/catalog`).
- `GeoMultiSelect` — Command + Popover, список стран ISO 3166-1 alpha-2 со статическими названиями (`lib/countries.ts`), выбранные как Badge с крестиком; ввод «au» находит Австралию по коду и названию.
- `OfferCombobox` — Command + Popover; запросы `GET /api/offers?q=` с debounce 250 мс; показывает `ID · название · страны`; поддерживает `excludeStreamId`. Под списком — время синхронизации каталога (`GET /api/offers/status`) и кнопка «Обновить каталог» (`POST /api/offers/refresh`, CAT-1).
- Кнопка «Создать» блокируется на время мутации (`isPending`); ошибки 422 раскладываются по полям из `errors[]`; 502 — Alert с `detail`, кодом запроса и, если есть, `context.campaign_id` + `rolled_back`.
- Успех: карточка с URL (CopyButton) и кнопкой «Открыть в редакторе».

## Редактор (`features/editor/`)

- `CampaignPage` — шапка кампании (имя, URL, флаги, «Получить потоки» = Fetch), список `StreamCard` по позициям.
- `StreamCard`:
  - не офферный поток — одна строка: имя, позиция, схема, подпись «Содержимое не редактируется»;
  - офферный — заголовок с бейджем «Есть изменения: N» (жёлтый фон карточки при `dirty`), баннеры (`readonly_reason`, `share_sum_invalid` + «Выровнять доли», `push.outcome_unknown` + «Проверить ещё раз», `last_push_error`), таблица `OfferRow`, `AddOfferControl`, панель `PushBar` (Push / Cancel активны при `dirty`), кнопка «История».
- `OfferRow` — ID, имя, страны, доля (если `changed.share` — «33 → 25»), статус-бейдж («Удалён», «Отключён в Keitaro», «Не опубликован»), кнопки Pin/Unpin (иконка с `aria-label`), Remove, Bring back (с Tooltip-объяснением, если неактивна). Серый стиль для `removed`.
- `AddOfferControl` — `OfferCombobox` с `excludeStreamId` + кнопка «Добавить».
- `PushBar` — Push открывает `AlertDialog` подтверждения, если активных офферов 0 (`confirm_empty`); во время мутации — спиннер, все кнопки потока заблокированы.
- `HistorySheet` — Sheet с лентой `GET /api/streams/{id}/events` (бесконечная прокрутка), разделение «Черновик» / «Опубликовано».
- Каждая мутация возвращает `StreamMutationResult`: хук обновляет кэш запроса кампании (`setQueryData` для потока) и показывает `notices` через toast (warning — жёлтый).
- **После ошибки мутации** (409/422/502) хук инвалидирует `["campaign", id]`: карточка перечитывается из нашей БД (без вызова Keitaro) и показывает актуальные `push`, `last_push_error`, `readonly_reason`.

## Состояние (TanStack Query)

| Ключ | Запрос | Настройки |
|---|---|---|
| `["campaigns"]` | `GET /api/campaigns?refresh=auto` | `staleTime: 30s` |
| `["campaign", id]` | `GET /api/campaigns/{id}` | `staleTime: Infinity` (меняется только нашими мутациями и Fetch) |
| `["offers", q, excludeStreamId]` | `GET /api/offers` | `staleTime: 5 min`, `enabled: q.length ≥ 1` |
| `["catalog"]` | `GET /api/catalog` | `staleTime: 10 min` |
| `["events", streamId]` | `GET /api/streams/{id}/events` | infinite |
| `["system"]` | `GET /api/system/status` | `refetchInterval: 30s` только на странице «Система» |

Глобально: `refetchOnWindowFocus: false`, `retry: 0` для мутаций, `retry: 1` для запросов только при сетевой ошибке. Это часть OBS-6: фокус вкладки и F5 загруженной карточки не вызывают Keitaro (карточка читается из нашей БД). `Layout` и `CampaignPage` **не** монтируют запросы `["campaigns"]` и `["catalog"]` — они живут только на своих страницах; индикатор профиля берёт данные из `/api/system/status` (без Keitaro). E2E-проверка на просроченных TTL: F5 карточки → `/__fake__/calls` без новых записей.

## API-клиент (`src/api/client.ts`)

- `request<T>(method, path, body?)`: генерирует `X-Request-ID` (`crypto.randomUUID()`), JSON, разбирает ошибку в `ApiError {status, code, detail, requestId, errors, context}`; сетевую ошибку — в `ApiError {status: 0, code: "network_error"}`.
- `ApiError` с `status ≥ 500` или `0` отправляется в логгер.
- Toast ошибки показывает `detail` и «Код: <первые 8 символов request_id>» с кнопкой копирования полного ID.

## Логгер (`src/lib/logger.ts`)

Подробности — [07-observability.md](07-observability.md#фронтенд). Подключается в `main.tsx` до рендера: `window.onerror`, `unhandledrejection`, `ErrorBoundary.componentDidCatch`, `QueryCache`/`MutationCache` `onError`.

## Тесты фронта (QA-2)

vitest + Testing Library + MSW:
- `CreateCampaignPage`: ошибки полей из 422; кнопка заблокирована во время запроса; успех показывает URL.
- `OfferRow`: состояния active/removed/disabled/none, доступность кнопок, подпись «33 → 25».
- `StreamCard`: белый → Push/Cancel неактивны; жёлтый → «Есть изменения: N»; баннеры по флагам; диалог пустого Push.
- `api/client`: разбор формата ошибки, request_id в заголовке.
- Toast ошибки: показывает `detail` и «Код: <8 символов>», кнопка копирует полный `request_id`.
- Баннер `push_settling` с обратным отсчётом.
- `logger`: дедупликация, деление пачки по 48 КБ, 429 не ставится в очередь.

## Адаптивность и доступность (UX-1, UX-2)

- < 640 px: таблица офферов → список карточек `OfferRow` (тот же компонент, другой layout), панель Push закреплена снизу.
- Все иконки-кнопки с `aria-label`; диалоги shadcn удерживают фокус; статусы — текстом, не только цветом; порядок Tab: строка → Pin → Remove/Bring back.
