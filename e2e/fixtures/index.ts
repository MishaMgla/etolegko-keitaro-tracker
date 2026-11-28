import { test as base, expect } from '@playwright/test';
import { createFake } from '../helpers/fake';
import { restartBackend, waitForReady } from '../helpers/backend';

type Fixtures = {
  fake: ReturnType<typeof createFake>;
  cleanState: void;
  restartBackend: () => Promise<void>;
};

export const test = base.extend<Fixtures>({
  fake: async ({ request }, use) => { await use(createFake(request)); },
  cleanState: [async ({ request, fake }, use) => {
    await fake.reset();
    const response = await request.post(`${process.env.E2E_BASE_URL || 'http://127.0.0.1:18080'}/api/__test__/reset`);
    expect(response.status()).toBe(204);
    await waitForReady(request);
    await use();
  }, { auto: true }],
  restartBackend: async ({ request }, use) => { await use(() => restartBackend(request)); },
});
export { expect };
