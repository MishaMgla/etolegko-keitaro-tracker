const EMPTY = '—';

const dateTimeFormat = new Intl.DateTimeFormat('ru-RU', {
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
});

/** Момент из API (ISO 8601) в местном времени: «27.11.2026, 14:05:09»; нет значения — «—». */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) {
    return EMPTY;
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? EMPTY : dateTimeFormat.format(date);
}

/** Изменение доли оффера: «33 → 25»; без изменения — просто «25». */
export function formatShareChange(before: number, after: number): string {
  return before === after ? String(after) : `${before} → ${after}`;
}

/** Короткий код запроса для показа пользователю: первые 8 символов `request_id`. */
export function shortRequestId(requestId: string): string {
  return requestId.slice(0, 8);
}
