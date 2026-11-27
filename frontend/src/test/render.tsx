import { type QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, type RenderOptions } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ReactElement, ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router';

import { createQueryClient } from '@/api/query-client';
import { Toaster } from '@/components/ui/sonner';
import { TooltipProvider } from '@/components/ui/tooltip';

import { trackQueryClient } from './query-clients';

/** Клиент с настройками приложения, но без повторов. */
export function createTestQueryClient(): QueryClient {
  return trackQueryClient(createQueryClient({ queries: { retry: false }, mutations: { retry: false } }));
}

export interface ProvidersOptions {
  /** Адрес, на котором «открыто» приложение. */
  route?: string;
  /** Шаблон маршрута (`/campaigns/:id`), если компоненту нужны параметры адреса. */
  path?: string;
  /** Отключите, если компонент сам рендерит `<Toaster />` (например, `Layout`). */
  toaster?: boolean;
  queryClient?: QueryClient;
}

/** Обёртка с провайдерами — для `render` и `renderHook`. */
export function createWrapper({
  route = '/',
  path,
  toaster = true,
  queryClient = createTestQueryClient(),
}: ProvidersOptions = {}) {
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <TooltipProvider>
          <MemoryRouter initialEntries={[route]}>
            {path ? (
              <Routes>
                <Route path={path} element={children} />
              </Routes>
            ) : (
              children
            )}
          </MemoryRouter>
          {toaster && <Toaster theme="light" richColors closeButton />}
        </TooltipProvider>
      </QueryClientProvider>
    );
  }
  return { Wrapper, queryClient };
}

export function renderWithProviders(
  ui: ReactElement,
  { route, path, toaster, queryClient, ...options }: ProvidersOptions & Omit<RenderOptions, 'wrapper'> = {},
) {
  const providers = createWrapper({ route, path, toaster, queryClient });
  const user = userEvent.setup();
  return {
    ...render(ui, { wrapper: providers.Wrapper, ...options }),
    queryClient: providers.queryClient,
    user,
  };
}
