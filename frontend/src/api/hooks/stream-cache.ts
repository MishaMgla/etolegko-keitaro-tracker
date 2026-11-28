import type { Query, QueryClient } from '@tanstack/react-query';

import type { CampaignView, StreamMutationResult } from '../types';
import { queryKeys } from './keys';
import { showNotices } from './notices';

/** Фильтр карточек кампаний, в которых есть этот поток (обычно ровно одна). */
function campaignsWithStream(streamId: number) {
  return {
    queryKey: queryKeys.allCampaignViews(),
    predicate: (query: Query) => {
      const campaign = query.state.data as CampaignView | undefined;
      return campaign?.streams.some((stream) => stream.id === streamId) ?? false;
    },
  };
}

export function streamCampaignVersions(queryClient: QueryClient, streamId: number): Map<string, number> {
  return new Map(
    queryClient
      .getQueryCache()
      .findAll(campaignsWithStream(streamId))
      .map((query) => [query.queryHash, query.state.dataUpdateCount]),
  );
}

/** История и подсказки офферов этого потока после действия над ним устарели. */
function invalidateStreamDerived(queryClient: QueryClient, streamId: number): void {
  void queryClient.invalidateQueries({ queryKey: queryKeys.events(streamId) });
  void queryClient.invalidateQueries({
    queryKey: queryKeys.allOffers(),
    predicate: (query) => query.queryKey[2] === streamId,
  });
}

/** Успех мутации редактора: поток в кэше карточки заменяется ответом, уведомления идут в toast. */
export async function applyStreamResult(
  queryClient: QueryClient,
  streamId: number,
  { stream, notices }: StreamMutationResult,
  versions: Map<string, number> | undefined,
): Promise<void> {
  const filters = campaignsWithStream(streamId);
  // Начатое раньше чтение карточки не должно перезаписать свежий поток старым.
  await queryClient.cancelQueries(filters);
  for (const query of queryClient.getQueryCache().findAll(filters)) {
    if (versions?.get(query.queryHash) !== query.state.dataUpdateCount) {
      void queryClient.invalidateQueries({ queryKey: query.queryKey, exact: true });
    } else {
      queryClient.setQueryData<CampaignView>(
        query.queryKey,
        (campaign) =>
          campaign && {
            ...campaign,
            streams: campaign.streams.map((item) => (item.id === stream.id ? stream : item)),
          },
      );
    }
  }
  invalidateStreamDerived(queryClient, streamId);
  showNotices(notices);
}

/**
 * Ошибка мутации редактора (409/422/502): карточка перечитывается из нашей БД и показывает
 * актуальные `push`, `last_push_error`, `readonly_reason`.
 */
export async function refreshAfterStreamError(queryClient: QueryClient, streamId: number): Promise<void> {
  invalidateStreamDerived(queryClient, streamId);
  await queryClient.invalidateQueries(campaignsWithStream(streamId));
}
