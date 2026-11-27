import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { request } from '../client';
import type {
  CampaignCreated,
  CampaignList,
  CampaignsRefresh,
  CampaignView,
  CreateCampaignIn,
  FetchResponse,
} from '../types';
import { queryKeys } from './keys';
import { showNotices } from './notices';
import { withQuery } from './path';

function listCampaigns(refresh: CampaignsRefresh) {
  return request<CampaignList>('GET', withQuery('/api/campaigns', { refresh }));
}

/** `GET /api/campaigns?refresh=auto` — бэкенд сам решает, пора ли идти в Keitaro. */
export function useCampaigns() {
  return useQuery({
    queryKey: queryKeys.campaigns(),
    queryFn: () => listCampaigns('auto'),
    staleTime: 30_000,
  });
}

/** Кнопка «Обновить»: `GET /api/campaigns?refresh=force`, результат ложится в кэш списка. */
export function useRefreshCampaigns() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => listCampaigns('force'),
    onSuccess: async (list) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.campaigns() });
      queryClient.setQueryData(queryKeys.campaigns(), list);
    },
  });
}

/**
 * `GET /api/campaigns/{id}`. Карточка меняется только нашими мутациями и Fetch, поэтому не устаревает.
 * Некорректный `id` (например, `NaN` из адреса) запрос не запускает.
 */
export function useCampaign(id: number) {
  return useQuery({
    queryKey: queryKeys.campaign(id),
    queryFn: () => request<CampaignView>('GET', `/api/campaigns/${id}`),
    staleTime: Infinity,
    enabled: Number.isInteger(id) && id > 0,
  });
}

/** `POST /api/campaigns/{id}/fetch` — «Получить потоки». */
export function useFetchCampaign(id: number) {
  const queryClient = useQueryClient();
  const queryKey = queryKeys.campaign(id);
  return useMutation({
    mutationFn: () => request<FetchResponse>('POST', `/api/campaigns/${id}/fetch`),
    onSuccess: async ({ campaign, notices }) => {
      await queryClient.cancelQueries({ queryKey, exact: true });
      queryClient.setQueryData(queryKey, campaign);
      // Fetch мог изменить любой поток: истории, подсказки офферов и список кампаний устарели.
      for (const stream of campaign.streams) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.events(stream.id) });
      }
      void queryClient.invalidateQueries({ queryKey: queryKeys.allOffers() });
      void queryClient.invalidateQueries({ queryKey: queryKeys.campaigns() });
      showNotices(notices);
    },
    onError: () => queryClient.invalidateQueries({ queryKey, exact: true }),
  });
}

/** `POST /api/campaigns`. Созданная карточка сразу кладётся в кэш. */
export function useCreateCampaign() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: CreateCampaignIn) => request<CampaignCreated>('POST', '/api/campaigns', input),
    onSuccess: ({ campaign }) => {
      queryClient.setQueryData(queryKeys.campaign(campaign.id), campaign);
    },
    // И после ошибки: неоткатившаяся кампания могла остаться в списке.
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.campaigns() });
    },
  });
}
