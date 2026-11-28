import { useMutation, useQueryClient } from '@tanstack/react-query';

import { request } from '../client';
import type { PushRequest, StreamMutationResult } from '../types';
import { mutationKeys } from './keys';
import { applyStreamResult, refreshAfterStreamError, streamCampaignVersions } from './stream-cache';

/** `POST /api/streams/{id}/push`; пустой поток публикуется только с `confirm_empty`. */
export function usePush(streamId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: mutationKeys.push(streamId),
    mutationFn: (body: PushRequest) =>
      request<StreamMutationResult>('POST', `/api/streams/${streamId}/push`, body),
    onMutate: () => streamCampaignVersions(queryClient, streamId),
    onSuccess: (result, _variables, versions) => applyStreamResult(queryClient, streamId, result, versions),
    onError: () => refreshAfterStreamError(queryClient, streamId),
  });
}

/** `POST /api/streams/{id}/push/recheck` — проверить незавершённую публикацию. */
export function useRecheck(streamId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: mutationKeys.recheck(streamId),
    mutationFn: () => request<StreamMutationResult>('POST', `/api/streams/${streamId}/push/recheck`),
    onMutate: () => streamCampaignVersions(queryClient, streamId),
    onSuccess: (result, _variables, versions) => applyStreamResult(queryClient, streamId, result, versions),
    onError: () => refreshAfterStreamError(queryClient, streamId),
  });
}
