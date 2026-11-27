import { MutationObserver } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { report } from '@/lib/logger';

import { ApiError } from './errors';
import { createQueryClient, queryClient, shouldRetryQuery } from './query-client';

vi.mock('@/lib/logger', () => ({ report: vi.fn() }));

const apiError = (status: number) =>
  new ApiError({ status, code: 'test', detail: 'Ошибка', requestId: 'id' });

describe('queryClient', () => {
  afterEach(() => {
    vi.mocked(report).mockClear();
  });

  it('не перезапрашивает данные по фокусу вкладки', () => {
    expect(queryClient.getDefaultOptions().queries?.refetchOnWindowFocus).toBe(false);
  });

  it('повторяет запрос один раз и только при сетевой ошибке', () => {
    expect(queryClient.getDefaultOptions().queries?.retry).toBe(shouldRetryQuery);
    expect(shouldRetryQuery(0, apiError(0))).toBe(true);
    expect(shouldRetryQuery(1, apiError(0))).toBe(false);
    expect(shouldRetryQuery(0, apiError(502))).toBe(false);
    expect(shouldRetryQuery(0, apiError(409))).toBe(false);
    expect(shouldRetryQuery(0, new Error('баг'))).toBe(false);
  });

  it('не повторяет мутации и не откладывает их без сети', () => {
    expect(queryClient.getDefaultOptions().mutations).toMatchObject({ retry: 0, networkMode: 'always' });
  });

  it('сообщает логгеру о неожиданных исключениях, но не повторяет ApiError', async () => {
    const client = createQueryClient({ queries: { retry: false } });
    const failQuery = (key: string, error: Error) =>
      client.fetchQuery({ queryKey: [key], queryFn: () => Promise.reject(error) }).catch(() => {});

    await failQuery('api', apiError(502));
    expect(report).not.toHaveBeenCalled();

    await failQuery('bug', new Error('баг запроса'));
    await new MutationObserver(client, { mutationFn: () => Promise.reject(new Error('баг мутации')) })
      .mutate()
      .catch(() => {});

    expect(vi.mocked(report).mock.calls.map(([entry]) => [entry.message, entry.context])).toEqual([
      ['баг запроса', { source: 'query' }],
      ['баг мутации', { source: 'mutation' }],
    ]);
    client.clear();
  });
});
