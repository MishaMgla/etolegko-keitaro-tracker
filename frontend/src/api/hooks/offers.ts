import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { request } from '../client';
import type { OffersRefreshResponse, OfferSearchResponse, OffersStatus } from '../types';
import { queryKeys } from './keys';
import { withQuery } from './path';

/**
 * `GET /api/offers?q=` — поиск по кэшу каталога; пустая строка запрос не запускает.
 * Задержку ввода (debounce) делает вызывающий компонент.
 * `excludeStreamId` убирает офферы, уже привязанные к потоку.
 */
export function useOffers(q: string, excludeStreamId?: number | null) {
  const query = q.trim();
  const streamId = excludeStreamId ?? null;
  return useQuery({
    queryKey: queryKeys.offers(query, streamId),
    queryFn: () =>
      request<OfferSearchResponse>(
        'GET',
        withQuery('/api/offers', { q: query, exclude_stream_id: streamId }),
      ),
    staleTime: 5 * 60_000,
    enabled: query.length >= 1,
  });
}

/** `GET /api/offers/status` — когда и сколько офферов синхронизировано. */
export function useOffersStatus() {
  return useQuery({
    queryKey: queryKeys.offersStatus(),
    queryFn: () => request<OffersStatus>('GET', '/api/offers/status'),
  });
}

/** `POST /api/offers/refresh` — перечитать каталог из Keitaro (CAT-1). */
export function useRefreshOffers() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => request<OffersRefreshResponse>('POST', '/api/offers/refresh'),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.allOffers() });
      // `in_catalog` и названия офферов в открытых карточках считаются из того же кэша каталога.
      void queryClient.invalidateQueries({ queryKey: queryKeys.allCampaignViews() });
    },
    // При ошибке в статусе появляется `last_error`.
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.offersStatus() }),
  });
}
