import type { ErrorSource } from '../types';

/** Ключи кэша TanStack Query (таблица «Состояние» в `06-frontend.md`). */
export const queryKeys = {
  campaigns: () => ['campaigns'] as const,
  /** Без `id` — префикс всех карточек. */
  allCampaignViews: () => ['campaign'] as const,
  campaign: (id: number) => ['campaign', id] as const,
  /** Префикс всех поисков по офферам. */
  allOffers: () => ['offers'] as const,
  offers: (q: string, excludeStreamId: number | null) => ['offers', q, excludeStreamId] as const,
  offersStatus: () => ['offers-status'] as const,
  catalog: () => ['catalog'] as const,
  events: (streamId: number) => ['events', streamId] as const,
  system: () => ['system'] as const,
  systemErrors: (source: ErrorSource | null, requestId: string | null, limit: number) =>
    ['system-errors', source, requestId, limit] as const,
};

/**
 * Ключи мутаций потока. По префиксу `mutationKeys.stream(id)` и `useIsMutating` видно,
 * что поток занят, — чтобы заблокировать все его кнопки.
 */
export const mutationKeys = {
  stream: (streamId: number) => ['stream', streamId] as const,
  streamAction: (streamId: number) => ['stream', streamId, 'action'] as const,
  push: (streamId: number) => ['stream', streamId, 'push'] as const,
  recheck: (streamId: number) => ['stream', streamId, 'recheck'] as const,
};
