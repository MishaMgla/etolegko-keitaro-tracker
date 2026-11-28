import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { queryKeys, useCampaign } from '@/api/hooks';
import {
  makeCampaignView,
  makeOfferRow,
  makeOfferSearchResponse,
  makeStreamMutationResult,
  makeStreamView,
  TEST_REQUEST_ID,
} from '@/test/factories';
import { server } from '@/test/msw';
import { createTestQueryClient, renderWithProviders } from '@/test/render';

import { StreamCard } from './StreamCard';

function Card() {
  const campaign = useCampaign(1);
  return campaign.data ? <StreamCard stream={campaign.data.streams[0]} /> : null;
}

describe('Добавление оффера', () => {
  it('исключает поток из поиска, отправляет ID и показывает обновлённые доли', async () => {
    let search = '';
    let body: unknown;
    const offers = [101, 102, 103, 104].map((offer_id) =>
      makeOfferRow({ offer_id, share: 25, base_share: offer_id === 101 ? 34 : 33, changed: { share: true } }),
    );
    server.use(
      http.get('/api/offers', ({ request }) => {
        search = new URL(request.url).searchParams.get('exclude_stream_id') ?? '';
        return HttpResponse.json(
          makeOfferSearchResponse({ items: [{ id: 104, name: 'Новый', countries: [] }] }),
        );
      }),
      http.post('/api/streams/11/offers', async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(
          makeStreamMutationResult({
            stream: makeStreamView({ offers, dirty: true, changes_count: 4 }),
            notices: [{ code: 'all_pinned_new_zero', level: 'warning', text: 'Все закреплены' }],
          }),
        );
      }),
    );
    const client = createTestQueryClient();
    client.setQueryData(queryKeys.campaign(1), makeCampaignView({ streams: [makeStreamView()] }));
    const { user } = renderWithProviders(<Card />, { queryClient: client });
    await user.click(screen.getByRole('button', { name: 'Оффер' }));
    await user.type(screen.getByRole('combobox', { name: 'Поиск оффера' }), 'Новый');
    await user.click(await screen.findByRole('option', { name: /Новый/ }));
    await user.click(screen.getByRole('button', { name: 'Добавить' }));
    expect(await screen.findAllByText('33 → 25')).toHaveLength(3);
    expect(screen.getByText('34 → 25')).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Офферы' })).toHaveClass('bg-yellow-50');
    expect(screen.getByText('Есть изменения: 4')).toBeInTheDocument();
    expect((await screen.findByText('Все закреплены')).closest('[data-sonner-toast]')).toHaveAttribute(
      'data-type',
      'warning',
    );
    expect(search).toBe('11');
    expect(body).toEqual({ offer_id: 104 });
  });

  it('показывает ошибку добавления с кодом запроса', async () => {
    server.use(
      http.post('/api/streams/11/offers', () =>
        HttpResponse.json(
          {
            code: 'offer_already_bound',
            detail: 'Оффер уже добавлен',
            request_id: TEST_REQUEST_ID,
            errors: [],
            context: {},
          },
          { status: 409 },
        ),
      ),
    );
    const { user } = renderWithProviders(<StreamCard stream={makeStreamView()} />);
    await user.click(screen.getByRole('button', { name: 'Оффер' }));
    await user.type(screen.getByRole('combobox', { name: 'Поиск оффера' }), '103');
    await user.click(await screen.findByRole('option', { name: /Оффер 103/ }));
    await user.click(screen.getByRole('button', { name: 'Добавить' }));
    expect(await screen.findByText('Оффер уже добавлен')).toBeInTheDocument();
    expect(screen.getByText('Код: 0f8fad5b')).toBeInTheDocument();
  });
});
