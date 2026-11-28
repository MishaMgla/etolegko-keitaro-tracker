# W2-09 Фронт: страница создаватора

| | |
|---|---|
| Статус | in_progress |
| Волна | 2 |
| Сложность | M |
| Требования PRD | CR-1, CR-2, CR-5, CR-6 (UI), UX-1, UX-2 (база) |
| Задачи техплана | T2.7 |

## Контекст

Форма из макета ТЗ: имя, гео, оффер и блок «Дополнительно» с доменом, группой и источником. Компоненты выбора стран и офферов готовы (W1-12). Бэкенд для `POST /api/campaigns` появится в W3-02 — здесь работа идёт против MSW по контракту `schema.d.ts`.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/spec/assets/03-creator-form-mockup.png` (макет)
- `docs/implementation/06-frontend.md` — «Создаватор», «Адаптивность и доступность»
- `docs/implementation/03-backend-api.md` — `POST /api/campaigns`, коды ошибок
- `frontend/src/features/creator/{GeoMultiSelect,OfferCombobox}.tsx`, `frontend/src/api/hooks/`, `frontend/src/test/*`

## Цель

Страница `/create` создаёт кампанию, показывает ошибки у полей и результат с URL и переходом в редактор.

## Владеет

```owned
frontend/src/features/creator/CreateCampaignPage.tsx
frontend/src/features/creator/CreateCampaignPage.test.tsx
```

- `frontend/src/features/creator/CreateCampaignPage.tsx`, `frontend/src/features/creator/CreateCampaignPage.test.tsx`

## План

- [x] 1. Форма react-hook-form + zod (`name` trim ≥ 1, `geo` ≥ 1, `offer` обязателен); блок «Дополнительно» (Collapsible) с селектами из `useCatalog`, значения по умолчанию из `defaults`, подсказка, если по умолчанию пусто.
- [x] 2. Отправка `useCreateCampaign`; кнопка заблокирована и со спиннером во время запроса.
- [x] 3. Ошибки: 422 → `errors[].field` у полей (`geo.0` → поле гео); 502 → Alert с `detail`, «Код: <8 символов>» и кнопкой копирования **полного** `request_id`, и, если есть, `context.campaign_id` + «откат выполнен / не выполнен» и `context.may_exist`.
- [x] 4. Успех: карточка с URL (CopyButton) и кнопкой «Открыть в редакторе» (`/campaigns/:id`).
- [x] 5. Адаптивность (одна колонка < 640 px), подписи полей, фокус на первом поле с ошибкой.
- [x] 6. Тесты, `verify`.

## Тесты

`CreateCampaignPage.test.tsx` (MSW):
- пустая отправка → ошибки у трёх полей без запроса к API;
- 422 с `errors: [{field: "geo.0", …}]` → сообщение у поля гео, фокус на нём;
- во время запроса кнопка `disabled`; двойной клик → один запрос (`callsTo("POST","/api/campaigns") === 1`);
- успех → URL и ссылка на `/campaigns/<id>`;
- 502 с `context.rolled_back=false` и `campaign_id` → в Alert ID кампании и «откат не выполнен»; кнопка копирования кладёт в буфер полный `request_id` (мок `navigator.clipboard`);
- значения по умолчанию из `GET /api/catalog` подставлены в «Дополнительно»; изменённый домен уходит в теле запроса.

## verify

```bash verify
(cd frontend && npx vitest run src/features/creator/CreateCampaignPage.test.tsx)
(cd frontend && npx tsc --noEmit && npx eslint src/features/creator)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Тексты на русском; все поля с подписями; работает с клавиатуры.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункты 1–2 — форма, «Дополнительно», отправка с блокировкой кнопки, тесты; дальше — ошибки, успех, фокус.

- итерация 1: проверил карточку успеха, адаптивность и фокус ошибок, добавил тесты; дальше — проверка оркестратором.

- итерация 2: запустил verify, воркер Vitest получил SIGTERM при нехватке памяти; дальше — повторить verify при достаточной памяти.

- итерация 3: проверил все сценарии и выполнил verify; дальше — проверка оркестратором.

- итерация 4: повторно проверил все критерии и verify; дальше — проверка оркестратором.

- итерация 5: повторно выполнил verify и проверил состав изменений; дальше — проверка оркестратором.

- итерация 6: повторно проверил тесты, verify и состав изменений; дальше — проверка оркестратором.

- итерация 7: повторно проверил тесты и verify; дальше — проверка оркестратором.
