# W3-05 Фронт: локальные действия и история

| | |
|---|---|
| Статус | in_progress |
| Волна | 3 |
| Сложность | L |
| Требования PRD | ED-5, ED-6, ED-7, ED-8, ED-11, ED-12, ED-17 (UI), SH-3, SH-4 (notices), QA-2 (часть) |
| Задачи техплана | T3.4, T3.5 |

## Контекст

Кнопки редактора до публикации: добавить оффер, удалить, вернуть, закрепить/открепить, выровнять доли, отменить, лента истории. Компоненты просмотра готовы (W2-10) и имеют слоты; Push и баннеры публикации добавит W4-03.

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/06-frontend.md` — «Редактор», «Состояние», «Адаптивность и доступность»
- `docs/plan/features.md` — «Действия»
- `frontend/src/features/editor/{StreamCard,OfferRow,CampaignPage}.tsx`, `frontend/src/features/creator/OfferCombobox.tsx`, `frontend/src/api/hooks/`, `frontend/src/test/*`

## Цель

Все локальные действия работают из UI, уведомления показываются, история открывается.

## Владеет

```owned
frontend/src/features/editor/AddOfferControl.tsx
frontend/src/features/editor/HistorySheet.tsx
frontend/src/features/editor/OfferActions.tsx
frontend/src/features/editor/AddOfferControl.test.tsx
frontend/src/features/editor/HistorySheet.test.tsx
frontend/src/features/editor/OfferActions.test.tsx
frontend/src/features/editor/StreamCard.tsx
frontend/src/features/editor/OfferRow.tsx
frontend/src/features/editor/StreamCard.test.tsx
```

- `frontend/src/features/editor/{AddOfferControl,HistorySheet,OfferActions}.tsx`, `frontend/src/features/editor/{AddOfferControl,HistorySheet,OfferActions}.test.tsx`
- правки `frontend/src/features/editor/StreamCard.tsx`, `OfferRow.tsx` (только подключение через слоты и кнопки «Выровнять», «Отменить», «История»)

## План

- [x] 1. `OfferActions` (в слот `OfferRow`): Pin/Unpin (иконка с `aria-label`), Remove, Bring back (неактивна с Tooltip при `!in_catalog`); недоступные по статусу — не показываются.
- [x] 2. `AddOfferControl` (в слот `StreamCard`): `OfferCombobox` с `excludeStreamId` + «Добавить».
- [x] 3. Кнопки потока: «Выровнять доли» (видна при `share_sum_invalid`), «Отменить» (активна при `dirty`), «История».
- [x] 4. `HistorySheet`: бесконечная прокрутка, разделы «Черновик» / «Опубликовано», доли до/после.
- [x] 5. Notices из ответа → toast (warning — жёлтый); ошибки → toast с кодом запроса (хук уже инвалидирует карточку).
- [x] 6. Все кнопки заблокированы, пока идёт мутация потока; работа с клавиатуры; < 640 px — действия в меню строки.
- [x] 7. Тесты, `verify`.
- [x] 90. **Доработка по ревью оркестратора (Codex sol).** Хуки `src/api/hooks/**` и бэкенд не трогай — их правит оркестратор.
  - уже открытое мобильное меню строки не обходит блокировку: при `readonly_reason` / `busy` / незавершённой публикации пункты открытого меню тоже disabled и запрос не уходит;
  - мобильное меню: для `removed` оффера вне каталога пункт «Вернуть» остаётся (disabled) с пояснением, а не заменяется текстом;
  - после закрытия «Истории» (Escape и крестик) фокус возвращается на кнопку «История» (`SheetTrigger` или явный возврат фокуса);
  - тесты: клик «Вернуть» (POST restore) и Unpin; Add из `34/33/33` → `25×4`, жёлтый фон и счётчик изменений; toast `all_pinned_new_zero` на ответ Add/Restore; блокировка всех действий, включая открытое меню; история — нет GET до открытия, подгрузка только после прокрутки выше порога (задай геометрию `scrollHeight`/`clientHeight`/`scrollTop`), возврат фокуса; пункт «Вернуть» вне каталога.

## Тесты

(MSW, `renderWithProviders`)
- `OfferActions.test.tsx`: для `active` — Pin и Remove; для `removed` — Bring back; `disabled` — ничего; `!in_catalog` → Bring back неактивна, Tooltip с объяснением; Remove → запрос и обновлённая строка «Удалён».
- `AddOfferControl.test.tsx`: выбор оффера → «Добавить» → POST с `offer_id`; поток в ответе с 4 строками «→ 25»; 409 `offer_already_bound` → toast с кодом.
- `StreamCard` (интеграция с действиями): notice `all_pinned_new_zero` → жёлтый toast; «Отменить» → POST cancel, поток белый; «Выровнять доли» видна только при `share_sum_invalid`.
- `HistorySheet.test.tsx`: открытие → GET events; прокрутка → запрос с `cursor`; разделы по `scope`.
- Блокировка: во время мутации кнопки потока `disabled`.

## verify

```bash verify
(cd frontend && npx vitest run src/features/editor)
(cd frontend && npx tsc --noEmit && npx eslint src/features/editor && npx prettier --check src)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Ни одна кнопка-иконка без доступного имени; действия доступны с клавиатуры.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: добавлены действия над офферами и тесты; дальше — добавление оффера и остальные действия потока.
- итерация 2: добавлено управление добавлением оффера и тесты; дальше — кнопки потока и история.

- итерация 3: добавлены кнопки потока и история с постраничной загрузкой; дальше — уведомления и блокировка действий.

- итерация 4: проверены уведомления и ошибки действий, добавлен тест жёлтого предупреждения; дальше — блокировка и мобильное меню.

- итерация 5: добавлены блокировка действий, мобильное меню и проверки; дальше — проверка оркестратором.

- итерация 1: исправлены блокировка мобильного меню и возврат фокуса, расширены тесты; дальше — ревью оркестратора.
