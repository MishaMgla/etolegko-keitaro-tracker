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
    // Изменяющие запросы принимаются только с разрешённым Origin; вне браузера его задаём сами.
    const appURL = process.env.E2E_BASE_URL || 'http://127.0.0.1:18080';
    const response = await request.post(`${appURL}/api/__test__/reset`, { headers: { Origin: appURL } });
    expect(response.status()).toBe(204);
    await waitForReady(request);
    await use();
  }, { auto: true }],
  restartBackend: async ({ request }, use) => { await use(() => restartBackend(request)); },
});
export { expect };
