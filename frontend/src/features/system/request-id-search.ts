const FULL_REQUEST_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export interface RequestIdSearch {
  /** Полный код: по нему фильтрует сервер весь журнал. */
  full?: string;
  /** Начало кода (например, 8 символов из toast): подсвечивается в загруженных записях. */
  prefix?: string;
}

/** Разбирает ввод в поле поиска. Бэкенд хранит `request_id` в нижнем регистре. */
export function parseRequestIdSearch(input: string): RequestIdSearch {
  const value = input.trim().toLowerCase();
  if (value === '') {
    return {};
  }
  return FULL_REQUEST_ID.test(value) ? { full: value } : { prefix: value };
}

export function matchesPrefix(requestId: string | null, prefix: string | undefined): boolean {
  return prefix !== undefined && requestId !== null && requestId.toLowerCase().startsWith(prefix);
}
