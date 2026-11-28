// Остальные хуки: адрес и тело запроса, настройки кэша и обновление кэша после мутаций.
import { renderHook, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import {
  makeCampaignCreated,
  makeCampaignList,
  makeCampaignListItem,
  makeCampaignView,
  makeErrorEvent,
  makeErrorsPage,
  makeEventsPage,
  makeFetchResponse,
  makeStreamEvent,
  makeStreamMutationResult,
  makeStreamView,
} from '@/test/factories';
import { callsTo, failWith, server } from '@/test/msw';
import { createWrapper } from '@/test/render';

import type { CampaignView } from '../types';
import {
  queryKeys,
  useCampaign,
  useCampaigns,
  useCatalog,
  useCreateCampaign,
  useFetchCampaign,
  useOffers,
  useOffersStatus,
  usePush,
  useRecheck,
  useRefreshCampaigns,
  useRefreshOffers,
  useStreamEvents,
  useSystemErrors,
  useSystemStatus,
} from '.';

function renderApiHook<T>(hook: () => T) {
  const { Wrapper, queryClient } = createWrapper();
  return { ...renderHook(hook, { wrapper: Wrapper }), queryClient };
}

/** Запоминает адреса и тела запросов к `path`. */
function capture(method: 'get' | 'post', path: string, response: () => Response) {
  const seen: { search: string; body: string }[] = [];
  server.use(
    http[method](path, async ({ request }) => {
      seen.push({ search: new URL(request.url).search, body: await request.text() });
      return response();
    }),
  );
  return seen;
}

/** `staleTime`, с которым создан запрос. */
function staleTimeOf(queryClient: ReturnType<typeof createWrapper>['queryClient'], key: readonly unknown[]) {
  const query = queryClient.getQueryCache().find({ queryKey: key });
  return query?.observers[0]?.options.staleTime;
}

describe('кампании', () => {
  it('useCampaigns читает список с refresh=auto и держит его свежим 30 с', async () => {
    const seen = capture('get', '/api/campaigns', () => HttpResponse.json(makeCampaignList()));
    const { result, queryClient } = renderApiHook(() => useCampaigns());

    await waitFor(() => expect(result.current.data).toEqual(makeCampaignList()));

    expect(seen).toEqual([{ search: '?refresh=auto', body: '' }]);
    expect(staleTimeOf(queryClient, queryKeys.campaigns())).toBe(30_000);
  });

  it('useRefreshCampaigns обновляет список с refresh=force', async () => {
    const fresh = makeCampaignList({ items: [makeCampaignListItem({ id: 5, name: 'Новая' })] });
    const { result } = renderApiHook(() => ({ list: useCampaigns(), refresh: useRefreshCampaigns() }));
    await waitFor(() => expect(result.current.list.isSuccess).toBe(true));
    const seen = capture('get', '/api/campaigns', () => HttpResponse.json(fresh));

    await result.current.refresh.mutateAsync();

    expect(seen).toEqual([{ search: '?refresh=force', body: '' }]);
    await waitFor(() => expect(result.current.list.data).toEqual(fresh));
  });

  it('useCampaign не устаревает', async () => {
    const { result, queryClient } = renderApiHook(() => useCampaign(3));

    await waitFor(() => expect(result.current.data?.id).toBe(3));

    expect(staleTimeOf(queryClient, queryKeys.campaign(3))).toBe(Infinity);
  });

  it('useCampaign перечитывает карточку, пока публикация выполняется', async () => {
    const running = makeStreamView({
      push: {
        status: 'pending',
        outcome_unknown: false,
        settling_until: null,
        started_at: '2026-11-28T12:00:00Z',
      },
    });
    let reads = 0;
    server.use(
      http.get('/api/campaigns/1', () => {
        reads += 1;
        return HttpResponse.json(makeCampaignView({ streams: [reads === 1 ? running : makeStreamView()] }));
      }),
    );
    const { result } = renderApiHook(() => useCampaign(1));

    await waitFor(() => expect(result.current.data?.streams[0].push).toBeNull(), { timeout: 4_000 });

    expect(reads).toBe(2);
  });

  it.each([Number.NaN, 0, -1, 1.5])('useCampaign(%s) не отправляет запрос', (id) => {
    const { result } = renderApiHook(() => useCampaign(id));

    expect(result.current.fetchStatus).toBe('idle');
    expect(callsTo('GET', '/api/campaigns/:id')).toBe(0);
  });

  it('useFetchCampaign кладёт свежую карточку в кэш', async () => {
    const campaign = makeCampaignView({ name: 'После Fetch' });
    server.use(http.post('/api/campaigns/1/fetch', () => HttpResponse.json(makeFetchResponse({ campaign }))));
    const { result } = renderApiHook(() => ({ card: useCampaign(1), fetch: useFetchCampaign(1) }));
    await waitFor(() => expect(result.current.card.isSuccess).toBe(true));

    await result.current.fetch.mutateAsync();

    await waitFor(() => expect(result.current.card.data).toEqual(campaign));
    expect(callsTo('GET', '/api/campaigns/1')).toBe(1);
  });

  it('useFetchCampaign не затирает карточку, обновлённую во время Fetch', async () => {
    let release = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.use(
      http.post('/api/campaigns/1/fetch', async () => {
        await gate;
        const campaign = makeCampaignView({ name: 'Старый ответ Fetch' });
        return HttpResponse.json(makeFetchResponse({ campaign }));
      }),
    );
    const { result, queryClient } = renderApiHook(() => ({
      card: useCampaign(1),
      fetch: useFetchCampaign(1),
    }));
    await waitFor(() => expect(result.current.card.isSuccess).toBe(true));
    const pending = result.current.fetch.mutateAsync();
    await waitFor(() => expect(callsTo('POST', '/api/campaigns/1/fetch')).toBe(1));
    queryClient.setQueryData(queryKeys.campaign(1), makeCampaignView({ name: 'Свежий черновик' }));
    const current = makeCampaignView({ name: 'Из БД' });
    server.use(http.get('/api/campaigns/1', () => HttpResponse.json(current)));

    release();
    await pending;

    await waitFor(() => expect(result.current.card.data).toEqual(current));
    expect(callsTo('GET', '/api/campaigns/1')).toBe(2);
  });

  it('useFetchCampaign после ошибки перечитывает карточку', async () => {
    failWith('POST', '/api/campaigns/:id/fetch', 409, 'sync_in_progress');
    const { result } = renderApiHook(() => ({ card: useCampaign(1), fetch: useFetchCampaign(1) }));
    await waitFor(() => expect(result.current.card.isSuccess).toBe(true));

    await expect(result.current.fetch.mutateAsync()).rejects.toMatchObject({ code: 'sync_in_progress' });

    expect(callsTo('GET', '/api/campaigns/1')).toBe(2);
  });

  it('useCreateCampaign отправляет форму, кладёт карточку в кэш и помечает список устаревшим', async () => {
    const created = makeCampaignCreated({ campaign: makeCampaignView({ id: 9 }) });
    const seen = capture('post', '/api/campaigns', () => HttpResponse.json(created, { status: 201 }));
    const { result, queryClient } = renderApiHook(() => useCreateCampaign());
    queryClient.setQueryData(queryKeys.campaigns(), makeCampaignList());
    const input = { name: 'Новая', geo: ['AU'], offer_id: 101 };

    await expect(result.current.mutateAsync(input)).resolves.toEqual(created);

    expect(JSON.parse(seen[0].body)).toEqual(input);
    expect(queryClient.getQueryData(queryKeys.campaign(9))).toEqual(created.campaign);
    expect(queryClient.getQueryState(queryKeys.campaigns())?.isInvalidated).toBe(true);
  });
});

describe('каталог', () => {
  it.each(['', '   '])('useOffers(%j) не отправляет запрос', (q) => {
    const { result } = renderApiHook(() => useOffers(q));

    expect(result.current.fetchStatus).toBe('idle');
    expect(callsTo('GET', '/api/offers')).toBe(0);
  });

  it('useOffers передаёт q и exclude_stream_id и держит ответ 5 минут', async () => {
    const seen = capture('get', '/api/offers', () => HttpResponse.json({ items: [], synced_at: null }));
    const { result, queryClient } = renderApiHook(() => useOffers(' a&b ', 11));

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(seen).toEqual([{ search: '?q=a%26b&exclude_stream_id=11', body: '' }]);
    expect(staleTimeOf(queryClient, queryKeys.offers('a&b', 11))).toBe(300_000);
  });

  it('useOffers без потока не передаёт exclude_stream_id', async () => {
    const seen = capture('get', '/api/offers', () => HttpResponse.json({ items: [], synced_at: null }));
    const { result } = renderApiHook(() => useOffers('au'));

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(seen[0].search).toBe('?q=au');
  });

  it('useRefreshOffers обновляет статус и результаты поиска', async () => {
    const { result } = renderApiHook(() => ({
      offers: useOffers('au'),
      status: useOffersStatus(),
      refresh: useRefreshOffers(),
    }));
    await waitFor(() => expect(result.current.offers.isSuccess).toBe(true));
    await waitFor(() => expect(result.current.status.isSuccess).toBe(true));

    await result.current.refresh.mutateAsync();

    expect(callsTo('POST', '/api/offers/refresh')).toBe(1);
    await waitFor(() => expect(callsTo('GET', '/api/offers')).toBe(2));
    await waitFor(() => expect(callsTo('GET', '/api/offers/status')).toBe(2));
  });

  it('useRefreshOffers перечитывает открытую карточку кампании', async () => {
    const { result } = renderApiHook(() => ({ card: useCampaign(1), refresh: useRefreshOffers() }));
    await waitFor(() => expect(result.current.card.isSuccess).toBe(true));

    await result.current.refresh.mutateAsync();

    await waitFor(() => expect(callsTo('GET', '/api/campaigns/1')).toBe(2));
  });

  it('useRefreshOffers после ошибки перечитывает только статус', async () => {
    failWith('POST', '/api/offers/refresh', 502, 'keitaro_unavailable');
    const { result } = renderApiHook(() => ({
      offers: useOffers('au'),
      status: useOffersStatus(),
      refresh: useRefreshOffers(),
    }));
    await waitFor(() => expect(result.current.offers.isSuccess).toBe(true));
    await waitFor(() => expect(result.current.status.isSuccess).toBe(true));

    await expect(result.current.refresh.mutateAsync()).rejects.toMatchObject({ status: 502 });

    expect(callsTo('GET', '/api/offers/status')).toBe(2);
    expect(callsTo('GET', '/api/offers')).toBe(1);
  });

  it('useCatalog держит справочники 10 минут', async () => {
    const { result, queryClient } = renderApiHook(() => useCatalog());

    await waitFor(() => expect(result.current.data?.defaults.domain_id).toBe(1));

    expect(staleTimeOf(queryClient, queryKeys.catalog())).toBe(600_000);
  });
});

describe('публикация', () => {
  it('usePush отправляет confirm_empty и обновляет поток в кэше', async () => {
    const stream = makeStreamView({ offers: [], active_share_sum: 0 });
    const seen = capture('post', '/api/streams/11/push', () =>
      HttpResponse.json(makeStreamMutationResult({ stream })),
    );
    const { result, queryClient } = renderApiHook(() => usePush(11));
    queryClient.setQueryData(queryKeys.campaign(1), makeCampaignView());

    await result.current.mutateAsync({ confirm_empty: true });

    expect(JSON.parse(seen[0].body)).toEqual({ confirm_empty: true });
    expect(queryClient.getQueryData<CampaignView>(queryKeys.campaign(1))?.streams[1]).toEqual(stream);
  });

  it('useRecheck обновляет поток в кэше', async () => {
    const stream = makeStreamView({ name: 'Проверен' });
    server.use(
      http.post('/api/streams/11/push/recheck', () =>
        HttpResponse.json(makeStreamMutationResult({ stream })),
      ),
    );
    const { result, queryClient } = renderApiHook(() => useRecheck(11));
    queryClient.setQueryData(queryKeys.campaign(1), makeCampaignView());

    await result.current.mutateAsync();

    expect(queryClient.getQueryData<CampaignView>(queryKeys.campaign(1))?.streams[1]).toEqual(stream);
  });

  it.each([
    ['usePush', '/api/streams/:id/push', 502],
    ['useRecheck', '/api/streams/:id/push/recheck', 409],
  ] as const)('%s после ошибки инвалидирует карточку', async (name, path, status) => {
    failWith('POST', path, status, 'keitaro_error');
    const { result, queryClient } = renderApiHook(() => ({
      usePush: usePush(11),
      useRecheck: useRecheck(11),
    }));
    queryClient.setQueryData(queryKeys.campaign(1), makeCampaignView());
    queryClient.setQueryData(queryKeys.campaign(2), makeCampaignView({ id: 2, streams: [] }));

    const mutation =
      name === 'usePush' ? result.current.usePush.mutateAsync({}) : result.current.useRecheck.mutateAsync();
    await expect(mutation).rejects.toMatchObject({ status });

    expect(queryClient.getQueryState(queryKeys.campaign(1))?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(queryKeys.campaign(2))?.isInvalidated).toBe(false);
  });
});

describe('история и система', () => {
  it('useStreamEvents листает страницы по next_cursor', async () => {
    server.use(
      http.get('/api/streams/11/events', ({ request }) => {
        const cursor = new URL(request.url).searchParams.get('cursor');
        return HttpResponse.json(
          cursor === null
            ? makeEventsPage({ items: [makeStreamEvent({ id: 2 })], next_cursor: 2 })
            : makeEventsPage({ items: [makeStreamEvent({ id: Number(cursor) - 1 })] }),
        );
      }),
    );
    const { result } = renderApiHook(() => useStreamEvents(11));
    await waitFor(() => expect(result.current.hasNextPage).toBe(true));

    await result.current.fetchNextPage();

    await waitFor(() => expect(result.current.data?.pages).toHaveLength(2));
    expect(result.current.data?.pages.flatMap((page) => page.items.map((item) => item.id))).toEqual([2, 1]);
    expect(result.current.hasNextPage).toBe(false);
  });

  it.each([
    [false, false],
    [true, 30_000],
  ])('useSystemStatus({ poll: %s }) — интервал %s', async (poll, interval) => {
    const { result, queryClient } = renderApiHook(() => useSystemStatus({ poll }));

    await waitFor(() => expect(result.current.data?.profile).toBe('fake'));

    const query = queryClient.getQueryCache().find({ queryKey: queryKeys.system() });
    expect(query?.observers[0]?.options.refetchInterval).toBe(interval);
  });

  it('useSystemErrors передаёт фильтры и курсор', async () => {
    const seen = capture('get', '/api/system/errors', () =>
      HttpResponse.json(makeErrorsPage({ items: [makeErrorEvent()], next_cursor: 40 })),
    );
    const { result } = renderApiHook(() => useSystemErrors({ source: 'frontend', requestId: 'abc' }));
    await waitFor(() => expect(result.current.hasNextPage).toBe(true));

    await result.current.fetchNextPage();

    expect(seen.map((call) => call.search)).toEqual([
      '?source=frontend&request_id=abc&limit=50',
      '?source=frontend&request_id=abc&cursor=40&limit=50',
    ]);
  });

  it('useSystemErrors без фильтров передаёт только limit', async () => {
    const seen = capture('get', '/api/system/errors', () => HttpResponse.json(makeErrorsPage()));
    const { result } = renderApiHook(() => useSystemErrors({ requestId: '' }));

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(seen[0].search).toBe('?limit=50');
  });
});
