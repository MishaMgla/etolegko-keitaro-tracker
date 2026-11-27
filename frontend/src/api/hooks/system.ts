import { useInfiniteQuery, useQuery } from '@tanstack/react-query';

import { request } from '../client';
import type { ErrorSource, ErrorsPage, SystemStatus } from '../types';
import { queryKeys } from './keys';
import { withQuery } from './path';

const POLL_INTERVAL_MS = 30_000;
const ERRORS_PAGE_SIZE = 50;

/** `GET /api/system/status`. `poll` включает только страница «Система» (раз в 30 с). */
export function useSystemStatus({ poll = false }: { poll?: boolean } = {}) {
  return useQuery({
    queryKey: queryKeys.system(),
    queryFn: () => request<SystemStatus>('GET', '/api/system/status'),
    refetchInterval: poll ? POLL_INTERVAL_MS : false,
  });
}

export interface SystemErrorsFilter {
  source?: ErrorSource;
  requestId?: string;
  limit?: number;
}

/** `GET /api/system/errors` — журнал ошибок страницами, новые сначала. */
export function useSystemErrors({ source, requestId, limit = ERRORS_PAGE_SIZE }: SystemErrorsFilter = {}) {
  return useInfiniteQuery({
    queryKey: queryKeys.systemErrors(source ?? null, requestId || null, limit),
    queryFn: ({ pageParam }) =>
      request<ErrorsPage>(
        'GET',
        withQuery('/api/system/errors', { source, request_id: requestId, cursor: pageParam, limit }),
      ),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next_cursor,
  });
}
