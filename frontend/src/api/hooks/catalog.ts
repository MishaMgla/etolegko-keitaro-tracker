import { useQuery } from '@tanstack/react-query';

import { request } from '../client';
import type { CatalogResponse } from '../types';
import { queryKeys } from './keys';

/** `GET /api/catalog` — домены, группы, источники трафика и значения по умолчанию. */
export function useCatalog() {
  return useQuery({
    queryKey: queryKeys.catalog(),
    queryFn: () => request<CatalogResponse>('GET', '/api/catalog'),
    staleTime: 10 * 60_000,
  });
}
