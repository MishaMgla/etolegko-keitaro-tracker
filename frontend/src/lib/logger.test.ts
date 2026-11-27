import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, type MockInstance, vi } from 'vitest';

import type { ClientLogEntry, ClientLogsRequest } from '@/api/types';
import { callsTo, failWith, server } from '@/test/msw';

import { __resetLoggerForTests, flushNow, initLogger, report } from './logger';

const KB = 1024;

/** Тела пачек, дошедших до бэкенда. */
let sent: string[];
let consoleError: MockInstance<typeof console.error>;
let consoleWarn: MockInstance<typeof console.warn>;

const batches = () => sent.map((body) => (JSON.parse(body) as ClientLogsRequest).entries);
const delivered = (): ClientLogEntry[] => batches().flat();
const bytes = (value: string) => new TextEncoder().encode(value).length;

/** Отправляет всё накопленное, пачку за пачкой. */
async function drain() {
  let before: number;
  do {
    before = sent.length;
    await flushNow();
  } while (sent.length > before);
}

beforeEach(() => {
  sent = [];
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
  consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
  consoleWarn = vi.spyOn(console, 'warn').mockImplementation(() => {});
  server.use(
    http.post('/api/client-logs', async ({ request }) => {
      sent.push(await request.text());
      return new HttpResponse(null, { status: 202 });
    }),
  );
});

afterEach(() => {
  __resetLoggerForTests();
  vi.useRealTimers();
  vi.unstubAllEnvs();
  Reflect.deleteProperty(navigator, 'sendBeacon');
});

describe('report', () => {
  it('заполняет url без строки запроса, user_agent, уровень и count', async () => {
    window.history.replaceState(null, '', '/campaigns/7?token=abc#part');

    report({
      message: 'Сломалось',
      stack: 'Error: Сломалось\n    at a',
      request_id: 'req-1',
      context: { a: 1 },
    });
    await flushNow();
    window.history.replaceState(null, '', '/');

    expect(delivered()).toEqual([
      {
        level: 'error',
        message: 'Сломалось',
        stack: 'Error: Сломалось\n    at a',
        url: `${window.location.origin}/campaigns/7`,
        user_agent: navigator.userAgent,
        request_id: 'req-1',
        context: { a: 1 },
        count: 1,
      },
    ]);
  });

  it('отправляет JSON со своим X-Request-ID', async () => {
    let headers: Headers | undefined;
    server.use(
      http.post('/api/client-logs', ({ request }) => {
        headers = request.headers;
        return new HttpResponse(null, { status: 202 });
      }),
    );

    report({ message: 'a' });
    await flushNow();

    expect(headers?.get('Content-Type')).toBe('application/json');
    expect(headers?.get('X-Request-ID')).toMatch(/^[0-9a-f-]{36}$/);
  });

  it('схлопывает одинаковые ошибки в одну запись со счётчиком', async () => {
    for (let i = 0; i < 3; i += 1) {
      report({ message: 'Повтор', stack: `Error: Повтор\n    at line${i}` });
    }
    await flushNow();

    expect(delivered()).toHaveLength(1);
    expect(delivered()[0].count).toBe(3);
  });

  it('различает ошибки с разной первой строкой стека', async () => {
    report({ message: 'Одно', stack: 'first@a.js:1' });
    report({ message: 'Одно', stack: 'second@b.js:2' });
    report({ message: 'Одно' });
    await flushNow();

    expect(delivered().map((entry) => entry.count)).toEqual([1, 1, 1]);
  });

  it('держит в очереди только 50 последних записей', async () => {
    for (let i = 0; i < 60; i += 1) {
      report({ message: `Ошибка ${i}` });
    }
    await drain();

    expect(batches().map((batch) => batch.length)).toEqual([20, 20, 10]);
    expect(delivered().map((entry) => entry.message)).toEqual(
      Array.from({ length: 50 }, (_, i) => `Ошибка ${i + 10}`),
    );
  });

  it('обрезает message и stack до 4 КБ, не разрывая символы', async () => {
    report({ message: `a${'😀'.repeat(2000)}`, stack: 'я'.repeat(5000) });
    await flushNow();

    const [entry] = delivered();
    expect(entry.message).toBe(`a${'😀'.repeat(1023)}`);
    expect(entry.stack).toBe('я'.repeat(2048));
  });

  it('укладывает в пачку и запись, все поля которой раздуты до предела', async () => {
    const huge = '\u0000"\\\n'.repeat(5000);
    report({
      level: huge,
      message: huge,
      stack: huge,
      request_id: huge,
      context: { huge },
    });
    await flushNow();

    expect(delivered()).toHaveLength(1);
    expect(bytes(sent[0])).toBeLessThanOrEqual(48 * KB);
    expect(bytes(delivered()[0].message)).toBeLessThanOrEqual(4 * KB);
    expect(delivered()[0].context).toEqual({ truncated: true });
  });

  it('не бросает и не теряет ошибку, если context не сериализуется', async () => {
    const circular: Record<string, unknown> = {};
    circular.self = circular;

    expect(() => report({ message: 'Цикл', context: circular })).not.toThrow();
    await flushNow();

    expect(delivered()[0].context).toEqual({ unserializable: true });
  });

  it('в dev дублирует ошибку в консоль', () => {
    report({ message: 'Видно в консоли' });

    expect(consoleError).toHaveBeenCalledWith('[logger]', 'Видно в консоли', expect.anything());
  });

  it('вне dev молчит в консоли и при записи, и при сбое отправки', async () => {
    vi.stubEnv('DEV', false);
    failWith('POST', '/api/client-logs', 500, 'internal_error');

    report({ message: 'Тихо' });
    await flushNow();

    expect(consoleError).not.toHaveBeenCalled();
    expect(consoleWarn).not.toHaveBeenCalled();
  });
});

describe('отправка', () => {
  it('делит 20 записей по 4 КБ на две пачки не больше 48 КБ', async () => {
    for (let i = 0; i < 20; i += 1) {
      report({ message: String(i).padStart(4 * KB, 'x') });
    }

    await vi.advanceTimersByTimeAsync(2000);
    await vi.waitFor(() => expect(sent).toHaveLength(1));
    await vi.advanceTimersByTimeAsync(2000);
    await vi.waitFor(() => expect(sent).toHaveLength(2));
    await vi.advanceTimersByTimeAsync(10_000);

    expect(callsTo('POST', '/api/client-logs')).toBe(2);
    for (const body of sent) {
      expect(bytes(body)).toBeLessThanOrEqual(48 * KB);
    }
    expect(delivered()).toHaveLength(20);
  });

  it('идёт не раньше чем через 2 секунды и не чаще раза в 2 секунды', async () => {
    report({ message: 'первая' });
    await vi.advanceTimersByTimeAsync(1000);
    report({ message: 'вторая' });
    await vi.advanceTimersByTimeAsync(999);
    expect(callsTo('POST', '/api/client-logs')).toBe(0);

    await vi.advanceTimersByTimeAsync(1);
    await vi.waitFor(() => expect(sent).toHaveLength(1));
    expect(delivered()).toHaveLength(2);

    report({ message: 'третья' });
    await vi.advanceTimersByTimeAsync(1900);
    expect(callsTo('POST', '/api/client-logs')).toBe(1);
    await vi.advanceTimersByTimeAsync(100);
    await vi.waitFor(() => expect(sent).toHaveLength(2));
  });

  it('при пустой очереди ничего не отправляет', async () => {
    await flushNow();

    expect(callsTo('POST', '/api/client-logs')).toBe(0);
  });

  it.each([
    ['ответ 413', 413],
    ['ответ 429', 429],
    ['ответ 500', 500],
    ['сетевая ошибка', 0],
  ])('%s: пачка отбрасывается, повтора и новой записи нет', async (_name, status) => {
    failWith('POST', '/api/client-logs', status, 'rate_limited');

    report({ message: 'Не дойдёт' });
    await expect(flushNow()).resolves.toBeUndefined();
    await vi.advanceTimersByTimeAsync(10_000);
    await flushNow();

    expect(callsTo('POST', '/api/client-logs')).toBe(1);
    // `report` пишет в console.error на каждый вызов: второго вызова не было.
    expect(consoleError).toHaveBeenCalledTimes(1);
    expect(consoleWarn).toHaveBeenCalledTimes(1);
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe('visibilitychange', () => {
  function changeVisibility(state: DocumentVisibilityState) {
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue(state);
    document.dispatchEvent(new Event('visibilitychange'));
  }

  function mockSendBeacon(accepted: boolean) {
    const sendBeacon = vi.fn<Navigator['sendBeacon']>(() => accepted);
    Object.defineProperty(navigator, 'sendBeacon', { configurable: true, value: sendBeacon });
    return sendBeacon;
  }

  function readBlob(blob: Blob): Promise<string> {
    return new Promise((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as string);
      reader.readAsText(blob);
    });
  }

  it('hidden: отправляет очередь через sendBeacon', async () => {
    const sendBeacon = mockSendBeacon(true);
    initLogger();
    report({ message: 'Перед закрытием' });

    changeVisibility('hidden');

    expect(sendBeacon).toHaveBeenCalledTimes(1);
    const [url, data] = sendBeacon.mock.calls[0];
    expect(url).toBe('/api/client-logs');
    const blob = data as Blob;
    expect(blob.type).toBe('application/json');
    const body = JSON.parse(await readBlob(blob)) as ClientLogsRequest;
    expect(body.entries.map((entry) => entry.message)).toEqual(['Перед закрытием']);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(callsTo('POST', '/api/client-logs')).toBe(0);
  });

  it('hidden без sendBeacon: отправляет сразу через fetch', async () => {
    initLogger();
    report({ message: 'Перед закрытием' });

    changeVisibility('hidden');

    // Таймер не двигаем: отправка не должна его ждать.
    await vi.waitFor(() => expect(sent).toHaveLength(1), { interval: 1 });
  });

  it.each([
    ['вернул false', () => false],
    [
      'бросил',
      () => {
        throw new TypeError('beacon');
      },
    ],
  ])('sendBeacon %s: пачка отбрасывается без новой записи', async (_name, implementation) => {
    const sendBeacon = mockSendBeacon(true).mockImplementation(implementation);
    initLogger();
    report({ message: 'Не примут' });

    changeVisibility('hidden');
    await vi.advanceTimersByTimeAsync(10_000);
    changeVisibility('hidden');

    expect(sendBeacon).toHaveBeenCalledTimes(1);
    expect(consoleError).toHaveBeenCalledTimes(1);
    expect(consoleWarn).toHaveBeenCalledTimes(1);
  });

  it('visible: ничего не отправляет', () => {
    const sendBeacon = mockSendBeacon(true);
    initLogger();
    report({ message: 'Подождёт таймера' });

    changeVisibility('visible');

    expect(sendBeacon).not.toHaveBeenCalled();
  });
});

describe('initLogger', () => {
  function rejectWith(reason: unknown) {
    // В jsdom нет PromiseRejectionEvent.
    window.dispatchEvent(Object.assign(new Event('unhandledrejection'), { reason }));
  }

  it('ставит в очередь необработанную ошибку', async () => {
    initLogger();
    const error = new TypeError('x is undefined');

    window.dispatchEvent(new ErrorEvent('error', { error, message: 'Uncaught TypeError' }));
    await flushNow();

    expect(delivered()).toEqual([
      expect.objectContaining({
        level: 'error',
        message: 'x is undefined',
        stack: expect.stringContaining('TypeError'),
        context: { source: 'window.onerror' },
        count: 1,
      }),
    ]);
  });

  it('без объекта ошибки берёт текст и место из события', async () => {
    initLogger();

    window.dispatchEvent(
      new ErrorEvent('error', { message: 'Script error.', filename: 'a.js', lineno: 3, colno: 5 }),
    );
    await flushNow();

    expect(delivered()[0]).toMatchObject({ message: 'Script error.', stack: 'a.js:3:5' });
  });

  it('ставит в очередь отклонённые промисы с любой причиной', async () => {
    initLogger();

    rejectWith(new Error('из промиса'));
    rejectWith('строка');
    rejectWith({ code: 1 });
    rejectWith(undefined);
    await flushNow();

    expect(delivered().map((entry) => entry.message)).toEqual([
      'из промиса',
      'строка',
      '{"code":1}',
      'undefined',
    ]);
    expect(delivered()[0].stack).toContain('из промиса');
    expect(delivered()[0].context).toEqual({ source: 'unhandledrejection' });
  });

  it('повторный вызов не подписывает второй раз', async () => {
    initLogger();
    initLogger();

    rejectWith('один раз');
    await flushNow();

    expect(delivered()[0].count).toBe(1);
  });
});
