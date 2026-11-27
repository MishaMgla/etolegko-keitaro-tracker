import { type DefaultOptions, MutationCache, QueryCache, QueryClient } from '@tanstack/react-query';

import { report } from '@/lib/logger';

import { isApiError } from './errors';

/** Повтор запроса — только один раз и только при сетевой ошибке. */
export function shouldRetryQuery(failureCount: number, error: unknown): boolean {
  return failureCount < 1 && isApiError(error) && error.status === 0;
}

/**
 * `ApiError` уже отправлен клиентом (если это сбой сервера или сети),
 * поэтому здесь сообщаем только о прочих исключениях — например, о баге в обработчике.
 */
function reportUnexpected(error: unknown, source: 'query' | 'mutation'): void {
  if (isApiError(error)) {
    return;
  }
  const { message, stack } = error instanceof Error ? error : new Error(String(error));
  report({ level: 'error', message, stack, context: { source } });
}

/** `overrides` нужны тестовому стенду; приложение использует настройки как есть. */
export function createQueryClient(overrides: DefaultOptions = {}): QueryClient {
  return new QueryClient({
    queryCache: new QueryCache({ onError: (error) => reportUnexpected(error, 'query') }),
    mutationCache: new MutationCache({ onError: (error) => reportUnexpected(error, 'mutation') }),
    defaultOptions: {
      queries: {
        // OBS-6: фокус вкладки не должен приводить к вызовам Keitaro.
        refetchOnWindowFocus: false,
        retry: shouldRetryQuery,
        // Бэкенд обычно на этой же машине: без сети запрос должен упасть с ошибкой, а не ждать.
        networkMode: 'always',
        ...overrides.queries,
      },
      mutations: {
        retry: 0,
        // Отложенная мутация (например, Push) не должна выполниться позже сама.
        networkMode: 'always',
        ...overrides.mutations,
      },
    },
  });
}

export const queryClient = createQueryClient();
