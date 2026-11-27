import { afterEach, describe, expect, it, vi } from 'vitest';

import { newRequestId } from './request-id';

const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

describe('newRequestId', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('возвращает новый UUID v4', () => {
    const first = newRequestId();

    expect(first).toMatch(UUID_V4);
    expect(newRequestId()).not.toBe(first);
  });

  it('работает без crypto.randomUUID (обычный http)', () => {
    const real = globalThis.crypto;
    vi.stubGlobal('crypto', { getRandomValues: real.getRandomValues.bind(real) });
    const first = newRequestId();

    expect(first).toMatch(UUID_V4);
    expect(newRequestId()).not.toBe(first);
  });
});
