import '@testing-library/jest-dom/vitest';

import { cleanup } from '@testing-library/react';
import { toast } from 'sonner';
import { afterAll, afterEach, beforeAll } from 'vitest';

import { installDomPolyfills } from './dom-polyfills';
import { resetCalls, server } from './msw';
import { clearQueryClients } from './query-clients';

installDomPolyfills();

beforeAll(() => {
  // Запрос без обработчика — ошибка: тесты не ходят в настоящую сеть.
  server.listen({ onUnhandledFrame: 'error' });
});

// Vitest запускается без globals, поэтому Testing Library сама не очищает DOM между тестами.
afterEach(async () => {
  cleanup();
  clearQueryClients();
  toast.dismiss();
  // Запросы, начатые размонтированными компонентами, могут долететь до MSW после cleanup —
  // даём им завершиться, чтобы они не попали в счётчик следующего теста.
  await new Promise((resolve) => setTimeout(resolve, 20));
  server.resetHandlers();
  resetCalls();
});

afterAll(() => {
  server.close();
});
