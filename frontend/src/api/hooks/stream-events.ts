import { useInfiniteQuery } from '@tanstack/react-query';

import { request } from '../client';
import type { EventsPage } from '../types';
import { queryKeys } from './keys';
import { withQuery } from './path';

/** `GET /api/streams/{id}/events` — история потока страницами, новые сначала. */
export function useStreamEvents(streamId: number) {
  return useInfiniteQuery({
    queryKey: queryKeys.events(streamId),
    queryFn: ({ pageParam }) =>
      request<EventsPage>('GET', withQuery(`/api/streams/${streamId}/events`, { cursor: pageParam })),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next_cursor,
  });
}
