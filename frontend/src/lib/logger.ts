// Отправка ошибок фронта на бэкенд (docs/implementation/07-observability.md, раздел «Фронтенд»).
import type { ClientLogEntry, ClientLogsRequest } from '@/api/types';
import { newRequestId } from '@/lib/request-id';

/** Что сообщает вызывающий код; `url`, `user_agent` и `count` заполняет сам логгер. */
export type LogReport = Pick<ClientLogEntry, 'message'> &
  Partial<Pick<ClientLogEntry, 'level' | 'stack' | 'request_id' | 'context'>>;

const ENDPOINT = '/api/client-logs';
const FLUSH_INTERVAL_MS = 2000;
const MAX_QUEUE_SIZE = 50;
const MAX_BATCH_ENTRIES = 20;
const MAX_BATCH_BYTES = 48 * 1024;
const MAX_TEXT_BYTES = 4 * 1024;
const MAX_URL_BYTES = 2 * 1024;
const MAX_SHORT_BYTES = 512;

interface QueuedEntry {
  fingerprint: string;
  entry: ClientLogEntry;
}

const encoder = new TextEncoder();

let queue: QueuedEntry[] = [];
let flushTimer: ReturnType<typeof setTimeout> | null = null;
let unsubscribe: (() => void) | null = null;

/** Подписывает логгер на глобальные ошибки. Вызывается в `main.tsx` до рендера. */
export function initLogger(): void {
  if (unsubscribe) {
    return;
  }
  window.addEventListener('error', onWindowError);
  window.addEventListener('unhandledrejection', onUnhandledRejection);
  document.addEventListener('visibilitychange', onVisibilityChange);
  unsubscribe = () => {
    window.removeEventListener('error', onWindowError);
    window.removeEventListener('unhandledrejection', onUnhandledRejection);
    document.removeEventListener('visibilitychange', onVisibilityChange);
  };
}

/** Ставит ошибку в очередь отправки. Никогда не бросает. */
export function report(entry: LogReport): void {
  try {
    if (import.meta.env.DEV) {
      console.error('[logger]', entry.message, entry);
    }
    enqueue(normalize(entry));
    scheduleFlush();
  } catch (cause) {
    warn('Ошибку не удалось поставить в очередь', cause);
  }
}

/** Отправляет одну пачку сразу, не дожидаясь таймера. Никогда не отклоняется. */
export async function flushNow(): Promise<void> {
  await flush(postBatch);
}

/** Очищает очередь, снимает таймер и подписки. Только для тестов. */
export function __resetLoggerForTests(): void {
  queue = [];
  cancelFlush();
  unsubscribe?.();
  unsubscribe = null;
}

function onWindowError(event: ErrorEvent): void {
  const error: unknown = event.error;
  // У ошибок чужих скриптов объекта нет — остаются только текст и место.
  const location = event.filename ? `${event.filename}:${event.lineno}:${event.colno}` : undefined;
  const { message, stack } = describe(error ?? event.message);
  report({
    level: 'error',
    message,
    stack: stack ?? location,
    context: { source: 'window.onerror' },
  });
}

function onUnhandledRejection(event: PromiseRejectionEvent): void {
  report({
    level: 'error',
    ...describe(event.reason),
    context: { source: 'unhandledrejection' },
  });
}

function onVisibilityChange(): void {
  // Вкладку могут закрыть, не дождавшись таймера: `sendBeacon` переживает закрытие страницы.
  if (document.visibilityState === 'hidden') {
    void flush(typeof navigator.sendBeacon === 'function' ? beaconBatch : postBatch);
  }
}

/** Текст и стек из чего угодно, что можно бросить. */
function describe(thrown: unknown): { message: string; stack?: string } {
  if (thrown instanceof Error) {
    return { message: thrown.message || thrown.name, stack: thrown.stack };
  }
  if (typeof thrown === 'string') {
    return { message: thrown || 'Неизвестная ошибка' };
  }
  try {
    return { message: JSON.stringify(thrown) ?? String(thrown) };
  } catch {
    return { message: 'Неизвестная ошибка' };
  }
}

function normalize({ level = 'error', message, stack, request_id, context }: LogReport): ClientLogEntry {
  return {
    level: truncate(level, MAX_SHORT_BYTES),
    message: truncate(message, MAX_TEXT_BYTES),
    stack: stack ? truncate(stack, MAX_TEXT_BYTES) : undefined,
    // Строка запроса и фрагмент не нужны для разбора и могут содержать ввод пользователя.
    url: truncate(window.location.origin + window.location.pathname, MAX_URL_BYTES),
    user_agent: truncate(navigator.userAgent, MAX_SHORT_BYTES),
    request_id: request_id ? truncate(request_id, MAX_SHORT_BYTES) : undefined,
    context: context ? boundContext(context) : undefined,
    count: 1,
  };
}

/**
 * Обрезает строку до `maxBytes` в UTF-8, не разрывая символы. Управляющие символы (кроме переносов
 * и табуляции) заменяются: в JSON каждый занял бы 6 байт, и одна запись могла бы не влезть в пачку.
 */
function truncate(value: string, maxBytes: number): string {
  const clean = value.replace(/\p{Cc}/gu, (char) => ('\n\r\t'.includes(char) ? char : '�'));
  const { read } = encoder.encodeInto(clean, new Uint8Array(maxBytes));
  return clean.slice(0, read);
}

/** Снимок `context`: слишком большой или несериализуемый не должен мешать отправке самой ошибки. */
function boundContext(context: NonNullable<LogReport['context']>): NonNullable<LogReport['context']> {
  try {
    const json = JSON.stringify(context);
    if (byteLength(json) > MAX_TEXT_BYTES) {
      return { truncated: true };
    }
    return JSON.parse(json) as NonNullable<LogReport['context']>;
  } catch {
    return { unserializable: true };
  }
}

function byteLength(value: string): number {
  return encoder.encode(value).length;
}

/** Одинаковые ошибки (текст и первая строка стека) схлопываются в одну запись со счётчиком. */
function enqueue(entry: ClientLogEntry): void {
  const fingerprint = JSON.stringify([entry.message, entry.stack?.split('\n', 1)[0] ?? '']);
  const same = queue.find((queued) => queued.fingerprint === fingerprint);
  if (same) {
    same.entry.count += 1;
    return;
  }
  queue.push({ fingerprint, entry });
  if (queue.length > MAX_QUEUE_SIZE) {
    queue.shift();
  }
}

function scheduleFlush(): void {
  if (flushTimer === null && queue.length > 0) {
    flushTimer = setTimeout(() => void flushNow(), FLUSH_INTERVAL_MS);
  }
}

function cancelFlush(): void {
  if (flushTimer !== null) {
    clearTimeout(flushTimer);
    flushTimer = null;
  }
}

/** Забирает из начала очереди столько записей, сколько помещается в одну пачку. */
function takeBatch(): ClientLogEntry[] {
  const batch: ClientLogEntry[] = [];
  let bytes = byteLength(JSON.stringify({ entries: [] } satisfies ClientLogsRequest));
  for (const { entry } of queue.slice(0, MAX_BATCH_ENTRIES)) {
    const separator = batch.length > 0 ? 1 : 0;
    bytes += separator + byteLength(JSON.stringify(entry));
    // Одна запись всегда меньше пачки: все её поля ограничены в `normalize`.
    if (bytes > MAX_BATCH_BYTES) {
      break;
    }
    batch.push(entry);
  }
  queue.splice(0, batch.length);
  return batch;
}

/**
 * Пачка уходит из очереди до отправки и не возвращается, чем бы отправка ни кончилась.
 * О неудаче нельзя сообщать через `report`: ошибка доставки порождала бы новую и так по кругу.
 */
async function flush(send: (body: string) => Promise<void>): Promise<void> {
  cancelFlush();
  try {
    const entries = takeBatch();
    // Таймер на остаток ставим до отправки: зависший запрос не должен останавливать очередь.
    scheduleFlush();
    if (entries.length > 0) {
      await send(JSON.stringify({ entries } satisfies ClientLogsRequest));
    }
  } catch (cause) {
    warn('Ошибки не доставлены, пачка отброшена', cause);
  }
}

/** Напрямую через `fetch`: `request` из `api/client` сам сообщает о сбоях в логгер. */
async function postBatch(body: string): Promise<void> {
  const response = await fetch(ENDPOINT, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Request-ID': newRequestId() },
    body,
    keepalive: true,
  });
  if (!response.ok) {
    throw new Error(`Сервер ответил ${response.status}`);
  }
}

async function beaconBatch(body: string): Promise<void> {
  if (!navigator.sendBeacon(ENDPOINT, new Blob([body], { type: 'application/json' }))) {
    throw new Error('Браузер не принял sendBeacon');
  }
}

function warn(message: string, cause: unknown): void {
  if (import.meta.env.DEV) {
    console.warn(`[logger] ${message}`, cause);
  }
}
