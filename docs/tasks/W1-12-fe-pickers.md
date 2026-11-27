# W1-12 Выбор стран и офферов

| | |
|---|---|
| Статус | in_progress |
| Волна | 1 |
| Сложность | M |
| Требования PRD | CR-1, CAT-1, CAT-2 (UI), UX-1, UX-2 (база) |
| Задачи техплана | T2.7 (компоненты) |

## Контекст

Два переиспользуемых компонента: мультиселект стран для формы создания и комбобокс офферов с автокомплитом — он же нужен в редакторе для добавления оффера (с исключением уже привязанных).

**Прочитай перед началом:**
- `AGENTS.md`
- `docs/implementation/06-frontend.md` — «Создаватор», «Адаптивность и доступность»
- `frontend/src/api/hooks/` (`useOffers`, `useOffersStatus`, `useRefreshOffers`), `frontend/src/lib/countries.ts`, `frontend/src/test/*`

## Цель

`GeoMultiSelect` и `OfferCombobox` работают с клавиатуры и мышью, корректно ищут, покрыты тестами.

## Владеет

```owned
frontend/src/features/creator/GeoMultiSelect.tsx
frontend/src/features/creator/GeoMultiSelect.test.tsx
frontend/src/features/creator/OfferCombobox.tsx
frontend/src/features/creator/OfferCombobox.test.tsx
```

- `frontend/src/features/creator/GeoMultiSelect.tsx`, `frontend/src/features/creator/GeoMultiSelect.test.tsx`
- `frontend/src/features/creator/OfferCombobox.tsx`, `frontend/src/features/creator/OfferCombobox.test.tsx`

## Контракт

- `<GeoMultiSelect value={string[]} onChange={(codes) => void} invalid?: boolean id?: string />`
- `<OfferCombobox value={number | null} onChange={(offer: {id, name, countries} | null) => void} excludeStreamId?: number invalid?: boolean id?: string />`

## План

- [x] 1. `GeoMultiSelect`: Command + Popover; поиск по коду и русскому названию; выбранные — Badge с кнопкой удаления (`aria-label="Убрать <страна>"`); Backspace в пустом поиске удаляет последнюю.
- [x] 2. `OfferCombobox`: debounce 250 мс; `useOffers(q, excludeStreamId)`; строки `ID · название · страны`; пустой результат — «Ничего не найдено»; под списком — время синхронизации (`useOffersStatus`) и кнопка «Обновить каталог» (`useRefreshOffers`, спиннер, toast при ошибке).
- [x] 3. Обе — полноценная работа с клавиатуры (стрелки, Enter, Escape), подписи для скринридеров, на ширине 375 px список не выходит за экран.
- [x] 4. Тесты, `verify`.

## Тесты

`GeoMultiSelect.test.tsx`: ввод «ав» → «Австралия» в списке; ввод «au» → тоже; Enter выбирает; повторный выбор не дублирует; крестик удаляет; Backspace в пустом поиске удаляет последнюю; `invalid` → `aria-invalid="true"`.

`OfferCombobox.test.tsx` (MSW): ввод «18002» → один запрос после паузы (debounce: три быстрых символа → один запрос); выбор вызывает `onChange` с объектом оффера; `excludeStreamId=5000` → параметр в запросе; пустой ответ → «Ничего не найдено»; кнопка «Обновить каталог» вызывает `POST /api/offers/refresh` и показывает новое время; ошибка обновления → toast с кодом запроса.

## verify

```bash verify
(cd frontend && npx vitest run src/features/creator/GeoMultiSelect.test.tsx src/features/creator/OfferCombobox.test.tsx)
(cd frontend && npx tsc --noEmit && npx eslint src/features/creator)
```

## Критерии приёмки

- [x] Все тесты из «Тесты» существуют и проходят.
- [x] `verify` проходит целиком.
- [x] Изменены только файлы из «Владеет».
- [x] Все интерактивные элементы доступны с клавиатуры и имеют доступные имена.

## Блокеры

_(пусто)_

## Журнал

- итерация 1: пункты 1–4 — `GeoMultiSelect`, `OfferCombobox`, 43 теста; клавиатура и 375 px проверены в headless Chrome на временном стенде (удалён), по итогам фокус после щелчка по стране остаётся в поиске и при низком экране список офферов не сжимается; `verify` проходит. Компоненты принимают только пропсы контракта (`aria-describedby` от `FormControl` они не пробрасывают — учесть в W2-09); дальше — приёмка.
