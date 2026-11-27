import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { report } from '@/lib/logger';
import { makeApiErrorBody } from '@/test/factories';
import { failWith, server } from '@/test/msw';

import { lastRequestId, request } from './client';
import { ApiError, isApiError } from './errors';

vi.mock('@/lib/logger', () => ({ report: vi.fn() }));

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

/** Запоминает запросы, пришедшие на `path`. */
function capture(method: 'get' | 'post', path: string, response: () => Response) {
  const seen: Request[] = [];
  server.use(
    http[method](path, ({ request: incoming }) => {
      seen.push(incoming.clone());
      return response();
    }),
  );
  return seen;
}

async function failure(promise: Promise<unknown>): Promise<ApiError> {
  const error: unknown = await promise.then(
    () => {
      throw new Error('Запрос должен был завершиться ошибкой');
    },
    (reason: unknown) => reason,
  );
  if (!isApiError(error)) {
    throw new Error(`Ожидался ApiError, получено: ${String(error)}`);
  }
  return error;
}

describe('request', () => {
  // `restoreMocks` не очищает вызовы у моков из фабрики `vi.mock`.
  afterEach(() => {
    vi.mocked(report).mockClear();
  });

  it('отправляет свой UUID в X-Request-ID у каждого запроса', async () => {
    const seen = capture('get', '/api/catalog', () => HttpResponse.json({}));

    await request('GET', '/api/catalog');
    const first = lastRequestId();
    await request('GET', '/api/catalog');

    const ids = seen.map((incoming) => incoming.headers.get('X-Request-ID'));
    expect(ids[0]).toMatch(UUID);
    expect(ids[1]).toMatch(UUID);
    expect(ids[0]).not.toBe(ids[1]);
    expect(ids).toEqual([first, lastRequestId()]);
  });

  it('передаёт тело как JSON и возвращает разобранный ответ', async () => {
    const seen = capture('post', '/api/streams/11/offers', () => HttpResponse.json({ ok: true }));

    await expect(request('POST', '/api/streams/11/offers', { offer_id: 5 })).resolves.toEqual({ ok: true });

    expect(seen[0].headers.get('Content-Type')).toBe('application/json');
    expect(await seen[0].json()).toEqual({ offer_id: 5 });
  });

  it('без тела не ставит Content-Type', async () => {
    const seen = capture('post', '/api/offers/refresh', () => HttpResponse.json({}));

    await request('POST', '/api/offers/refresh');

    expect(seen[0].headers.has('Content-Type')).toBe(false);
    expect(await seen[0].text()).toBe('');
  });

  it('превращает ответ 409 в ApiError со всеми полями', async () => {
    const body = makeApiErrorBody({
      code: 'push_settling',
      detail: 'Проверяем публикацию',
      request_id: 'server-request-id',
      errors: [{ field: 'geo.0', message: 'Неизвестная страна' }],
      context: { retry_after_seconds: 12 },
    });
    capture('post', '/api/streams/11/push', () => HttpResponse.json(body, { status: 409 }));

    const error = await failure(request('POST', '/api/streams/11/push', {}));

    expect(error).toBeInstanceOf(Error);
    expect(error).toMatchObject({
      status: 409,
      code: 'push_settling',
      detail: 'Проверяем публикацию',
      message: 'Проверяем публикацию',
      requestId: 'server-request-id',
      errors: body.errors,
      context: { retry_after_seconds: 12 },
    });
    expect(report).not.toHaveBeenCalled();
  });

  it('сетевую ошибку превращает в network_error и сообщает логгеру', async () => {
    failWith('GET', '/api/catalog', 0, 'network_error');

    const error = await failure(request('GET', '/api/catalog'));

    expect(error).toMatchObject({ status: 0, code: 'network_error', errors: [], context: {} });
    expect(error.requestId).toBe(lastRequestId());
    expect(report).toHaveBeenCalledTimes(1);
    expect(report).toHaveBeenCalledWith(expect.objectContaining({ request_id: error.requestId }));
  });

  it('сообщает логгеру об ответе 5xx без строки запроса', async () => {
    failWith('GET', '/api/offers', 502, 'keitaro_error');

    const error = await failure(request('GET', '/api/offers?q=secret'));

    expect(error.status).toBe(502);
    expect(report).toHaveBeenCalledTimes(1);
    expect(report).toHaveBeenCalledWith(
      expect.objectContaining({
        message: 'ApiError 502 keitaro_error: GET /api/offers',
        context: { status: 502, code: 'keitaro_error', method: 'GET', path: '/api/offers' },
      }),
    );
    expect(JSON.stringify(vi.mocked(report).mock.calls[0][0].context)).not.toContain('secret');
  });

  it('ответ не в формате бэкенда превращает в http_error с request_id из заголовка', async () => {
    capture(
      'get',
      '/api/catalog',
      () =>
        new HttpResponse('<html>Bad Gateway</html>', { status: 502, headers: { 'X-Request-ID': 'proxy' } }),
    );

    const error = await failure(request('GET', '/api/catalog'));

    expect(error).toMatchObject({ status: 502, code: 'http_error', requestId: 'proxy' });
  });

  it('успешный ответ не в JSON — invalid_response', async () => {
    capture('get', '/api/catalog', () => new HttpResponse('<html></html>'));

    const error = await failure(request('GET', '/api/catalog'));

    expect(error).toMatchObject({ status: 200, code: 'invalid_response' });
  });

  it.each([204, 202])('пустой ответ %i даёт undefined', async (status) => {
    capture('post', '/api/client-logs', () => new HttpResponse(null, { status }));

    await expect(request('POST', '/api/client-logs', { entries: [] })).resolves.toBeUndefined();
  });
});
