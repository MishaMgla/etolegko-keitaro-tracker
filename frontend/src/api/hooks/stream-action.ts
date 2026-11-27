import { useMutation, useQueryClient } from '@tanstack/react-query';

import { request } from '../client';
import type { StreamMutationResult, StreamOfferRequest } from '../types';
import { mutationKeys } from './keys';
import { applyStreamResult, refreshAfterStreamError } from './stream-cache';

/** Локальное действие над черновиком потока. */
export type StreamAction =
  | { type: 'add' | 'remove' | 'restore' | 'pin' | 'unpin'; offerId: number }
  | { type: 'normalize' | 'cancel' };

function sendStreamAction(streamId: number, action: StreamAction) {
  const base = `/api/streams/${streamId}`;
  switch (action.type) {
    case 'add': {
      const body: StreamOfferRequest = { offer_id: action.offerId };
      return request<StreamMutationResult>('POST', `${base}/offers`, body);
    }
    case 'remove':
    case 'restore':
    case 'pin':
    case 'unpin':
      return request<StreamMutationResult>('POST', `${base}/offers/${action.offerId}/${action.type}`);
    case 'normalize':
    case 'cancel':
      return request<StreamMutationResult>('POST', `${base}/${action.type}`);
  }
}

/** Добавить, убрать, вернуть, закрепить, открепить оффер; выровнять доли; отменить изменения. */
export function useStreamAction(streamId: number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: mutationKeys.streamAction(streamId),
    mutationFn: (action: StreamAction) => sendStreamAction(streamId, action),
    onSuccess: (result) => applyStreamResult(queryClient, streamId, result),
    onError: () => refreshAfterStreamError(queryClient, streamId),
  });
}
