import { screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { queryKeys } from '@/api/hooks';
import { makeCampaignView, makeOfferRow, makeStreamMutationResult, makeStreamView } from '@/test/factories';
import { createTestQueryClient, renderWithProviders } from '@/test/render';
import { callsTo, server } from '@/test/msw';

import { StreamCard } from './StreamCard';

describe('Действия оффера', () => {
  it('показывает действия по статусу и объясняет отсутствие в каталоге', async () => {
    const stream = makeStreamView({
      offers: [
        makeOfferRow(),
        makeOfferRow({ offer_id: 102, status: 'removed', in_catalog: false }),
        makeOfferRow({ offer_id: 103, status: 'disabled' }),
      ],
    });
    const { user } = renderWithProviders(<StreamCard stream={stream} />);
    const rows = screen.getAllByRole('row');
    expect(within(rows[1]).getByRole('button', { name: 'Закрепить' })).toBeInTheDocument();
    expect(within(rows[1]).getByRole('button', { name: 'Удалить' })).toBeInTheDocument();
    expect(within(rows[2]).getByRole('button', { name: 'Вернуть' })).toBeDisabled();
    await user.hover(within(rows[2]).getByText('Вернуть').parentElement!);
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Оффера нет в каталоге');
    expect(within(rows[3]).queryByRole('button')).not.toBeInTheDocument();
  });

  it('открывает меню строки с клавиатуры и выполняет действие', async () => {
    const { user } = renderWithProviders(
      <StreamCard stream={makeStreamView({ offers: [makeOfferRow()] })} />,
    );
    const trigger = screen.getByRole('button', { name: 'Действия оффера' });
    trigger.focus();
    await user.keyboard('{Enter}');
    expect(await screen.findByRole('menuitem', { name: 'Закрепить' })).toHaveFocus();
    await user.keyboard('{Enter}');
    expect(callsTo('POST', '/api/streams/11/offers/101/pin')).toBe(1);
  });

  it('удаляет оффер и обновляет строку из ответа', async () => {
    const removed = makeOfferRow({ status: 'removed', share: 0 });
    server.use(
      http.post('/api/streams/11/offers/101/remove', () =>
        HttpResponse.json(makeStreamMutationResult({ stream: makeStreamView({ offers: [removed] }) })),
      ),
    );
    const campaign = makeCampaignView({ streams: [makeStreamView({ offers: [makeOfferRow()] })] });
    const queryClient = createTestQueryClient();
    queryClient.setQueryData(queryKeys.campaign(1), campaign);
    const { user } = renderWithProviders(<StreamCardFromCache />, { queryClient });
    await user.click(await screen.findByRole('button', { name: 'Удалить' }));
    expect(await screen.findByText('Удалён')).toBeInTheDocument();
  });
});

import { useCampaign } from '@/api/hooks';
function StreamCardFromCache() {
  const campaign = useCampaign(1);
  return campaign.data ? <StreamCard stream={campaign.data.streams[0]} /> : null;
}
