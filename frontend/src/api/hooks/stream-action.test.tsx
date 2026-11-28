import { screen } from '@testing-library/react';
import { renderHook, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import {
  makeCampaignView,
  makeNotice,
  makeOfferRow,
  makeStreamMutationResult,
  makeStreamView,
} from '@/test/factories';
import { callsTo, failWith, server } from '@/test/msw';
import { createWrapper, renderWithProviders } from '@/test/render';

import type { CampaignView } from '../types';
import { useCampaign, useFetchCampaign } from './campaigns';
import { queryKeys } from './keys';
import { useOffers } from './offers';
import { type StreamAction, useStreamAction } from './stream-action';
import { useStreamEvents } from './stream-events';

function useEditor() {
  return { campaign: useCampaign(1), action: useStreamAction(11) };
}

async function renderEditor() {
  const { Wrapper, queryClient } = createWrapper();
  const hook = renderHook(useEditor, { wrapper: Wrapper });
  await waitFor(() => expect(hook.result.current.campaign.isSuccess).toBe(true));
  return { ...hook, queryClient };
}

describe('useStreamAction', () => {
  it('заменяет поток в кэше карточки без повторного чтения', async () => {
    const updated = makeStreamView({
      dirty: true,
      changes_count: 1,
      offers: [makeOfferRow({ offer_id: 103, share: 100 })],
    });
    server.use(
      http.post('/api/streams/11/offers', () =>
        HttpResponse.json(makeStreamMutationResult({ stream: updated })),
      ),
    );
    const { result, queryClient } = await renderEditor();
    const other = makeCampaignView({ id: 2, streams: [makeStreamView({ id: 99 })] });
    queryClient.setQueryData(queryKeys.campaign(2), other);

    await result.current.action.mutateAsync({ type: 'add', offerId: 103 });

    const cached = queryClient.getQueryData<CampaignView>(queryKeys.campaign(1));
    expect(cached?.streams).toEqual([makeCampaignView().streams[0], updated]);
    await waitFor(() => expect(result.current.campaign.data?.streams[1]).toEqual(updated));
    expect(queryClient.getQueryData(queryKeys.campaign(2))).toBe(other);
    expect(callsTo('GET', '/api/campaigns/1')).toBe(1);
  });

  it('перечитывает карточку, если Fetch обновил её до ответа Add', async () => {
    let release = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const fetched = makeCampaignView({ name: 'После Fetch' });
    const current = makeCampaignView({ name: 'Из базы' });
    server.use(
      http.post('/api/streams/11/offers', async () => {
        await gate;
        return HttpResponse.json(makeStreamMutationResult({ stream: makeStreamView({ dirty: true }) }));
      }),
      http.post('/api/campaigns/1/fetch', () => HttpResponse.json({ campaign: fetched, notices: [] })),
    );
    const { Wrapper } = createWrapper();
    const { result } = renderHook(
      () => ({ card: useCampaign(1), action: useStreamAction(11), fetch: useFetchCampaign(1) }),
      { wrapper: Wrapper },
    );
    await waitFor(() => expect(result.current.card.isSuccess).toBe(true));
    const pending = result.current.action.mutateAsync({ type: 'add', offerId: 103 });
    await waitFor(() => expect(callsTo('POST', '/api/streams/11/offers')).toBe(1));
    await result.current.fetch.mutateAsync();
    await waitFor(() => expect(result.current.card.data).toEqual(fetched));
    server.use(http.get('/api/campaigns/1', () => HttpResponse.json(current)));
    release();
    await pending;
    await waitFor(() => expect(result.current.card.data).toEqual(current));
    expect(callsTo('GET', '/api/campaigns/1')).toBe(2);
  });

  it('не теряет перечитывание карточки, отменённое следующей правкой', async () => {
    const { result, queryClient } = await renderEditor();
    const fresh = makeCampaignView({ name: 'Из БД' });
    let release = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.use(
      http.get('/api/campaigns/1', async () => {
        await gate;
        return HttpResponse.json(fresh);
      }),
    );
    void queryClient.invalidateQueries({ queryKey: queryKeys.campaign(1), exact: true });
    await waitFor(() => expect(callsTo('GET', '/api/campaigns/1')).toBe(2));

    const done = result.current.action.mutateAsync({ type: 'pin', offerId: 101 });
    await waitFor(() => expect(callsTo('GET', '/api/campaigns/1')).toBe(3));
    release();
    await done;

    await waitFor(() => expect(result.current.campaign.data).toEqual(fresh));
  });

  it.each(['remove', 'restore', 'pin', 'unpin'] as const)('%s вызывает свой эндпоинт', async (type) => {
    const { result } = await renderEditor();

    await result.current.action.mutateAsync({ type, offerId: 101 });

    expect(callsTo('POST', `/api/streams/11/offers/101/${type}`)).toBe(1);
  });

  it.each(['normalize', 'cancel'] as const)('%s вызывает свой эндпоинт', async (type) => {
    const { result } = await renderEditor();

    await result.current.action.mutateAsync({ type });

    expect(callsTo('POST', `/api/streams/11/${type}`)).toBe(1);
  });

  it('add отправляет offer_id', async () => {
    let body: unknown;
    server.use(
      http.post('/api/streams/11/offers', async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeStreamMutationResult());
      }),
    );
    const { result } = await renderEditor();
    const action: StreamAction = { type: 'add', offerId: 103 };

    await result.current.action.mutateAsync(action);

    expect(body).toEqual({ offer_id: 103 });
  });

  it('после ошибки 409 перечитывает карточку', async () => {
    failWith('POST', '/api/streams/:id/offers/:offerId/remove', 409, 'stream_readonly');
    const { result } = await renderEditor();
    server.use(
      http.get('/api/campaigns/1', () => HttpResponse.json(makeCampaignView({ name: 'Перечитанная' }))),
    );

    await expect(result.current.action.mutateAsync({ type: 'remove', offerId: 101 })).rejects.toMatchObject({
      status: 409,
      code: 'stream_readonly',
    });

    expect(callsTo('GET', '/api/campaigns/1')).toBe(2);
    await waitFor(() => expect(result.current.campaign.data?.name).toBe('Перечитанная'));
  });

  it('обновляет историю и подсказки офферов своего потока', async () => {
    const { Wrapper } = createWrapper();
    const { result } = renderHook(
      () => ({
        action: useStreamAction(11),
        events: useStreamEvents(11),
        offers: useOffers('оф', 11),
        otherOffers: useOffers('оф', 12),
      }),
      { wrapper: Wrapper },
    );
    await waitFor(() => expect(result.current.events.isSuccess).toBe(true));
    await waitFor(() => expect(callsTo('GET', '/api/offers')).toBe(2));

    await result.current.action.mutateAsync({ type: 'cancel' });

    await waitFor(() => expect(callsTo('GET', '/api/streams/11/events')).toBe(2));
    await waitFor(() => expect(callsTo('GET', '/api/offers')).toBe(3));
  });

  it('показывает уведомления из ответа', async () => {
    server.use(
      http.post('/api/streams/11/cancel', () =>
        HttpResponse.json(
          makeStreamMutationResult({
            notices: [
              makeNotice({ text: 'Черновик отменён' }),
              makeNotice({ level: 'warning', text: 'Доли не сходятся' }),
            ],
          }),
        ),
      ),
    );
    function CancelButton() {
      const action = useStreamAction(11);
      return <button onClick={() => action.mutate({ type: 'cancel' })}>Отменить</button>;
    }
    const { user } = renderWithProviders(<CancelButton />);

    await user.click(screen.getByRole('button', { name: 'Отменить' }));

    const warning = await screen.findByText('Доли не сходятся');
    expect(warning.closest('[data-sonner-toast]')).toHaveAttribute('data-type', 'warning');
    expect(screen.getByText('Черновик отменён').closest('[data-sonner-toast]')).toHaveAttribute(
      'data-type',
      'info',
    );
  });
});
