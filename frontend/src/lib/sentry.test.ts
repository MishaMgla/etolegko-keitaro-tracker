import { afterEach, describe, expect, it, vi } from 'vitest';
import * as Sentry from '@sentry/react';

import { initSentry } from './sentry';

vi.mock('@sentry/react', () => ({ init: vi.fn() }));
vi.mock('@/api/client', () => ({ lastRequestId: () => 'request-123' }));

afterEach(() => {
  vi.unstubAllEnvs();
  vi.clearAllMocks();
});

describe('initSentry', () => {
  it('не запускает SDK без DSN', () => {
    vi.stubEnv('VITE_SENTRY_DSN', '');
    initSentry();
    expect(Sentry.init).not.toHaveBeenCalled();
  });

  it('очищает URL и добавляет идентификатор запроса', () => {
    vi.stubEnv('VITE_SENTRY_DSN', 'https://public@example.invalid/1');
    initSentry();
    const options = vi.mocked(Sentry.init).mock.calls[0][0];
    expect(options?.dsn).toBe('https://public@example.invalid/1');
    const event = options?.beforeSend?.(
      { type: undefined, request: { url: 'https://example.invalid/path?secret=123#part' } },
      {},
    );
    expect(event).toEqual({
      request: { url: 'https://example.invalid/path#part' },
      tags: { request_id: 'request-123' },
    });
  });
});
