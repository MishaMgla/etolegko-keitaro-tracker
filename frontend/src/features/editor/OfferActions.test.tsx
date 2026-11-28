import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { queryKeys, usePush } from '@/api/hooks';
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

  it('блокирует уже открытое меню при переходе потока в readonly', async () => {
    const stream = makeStreamView({ offers: [makeOfferRow()] });
    const { user, rerender } = renderWithProviders(<StreamCard stream={stream} />);
    await user.click(screen.getByRole('button', { name: 'Действия оффера' }));
    rerender(<StreamCard stream={{ ...stream, readonly_reason: 'deleted_in_keitaro' }} />);
    const item = screen.getByRole('menuitem', { name: 'Удалить' });
    expect(item).toHaveAttribute('data-disabled');
    await user.click(item);
    expect(callsTo('POST', '/api/streams/11/offers/101/remove')).toBe(0);
  });

  it('блокирует открытое меню и остальные действия во время публикации', async () => {
    let release!: () => void;
    server.use(
      http.post('/api/streams/11/push', async () => {
        await new Promise<void>((resolve) => {
          release = resolve;
        });
        return HttpResponse.json(makeStreamMutationResult());
      }),
    );
    function CardWithPush() {
      const push = usePush(11);
      return (
        <>
          <button onClick={() => push.mutate({})}>Публикация</button>
          <StreamCard
            stream={makeStreamView({ dirty: true, share_sum_invalid: true, offers: [makeOfferRow()] })}
          />
        </>
      );
    }
    const { user } = renderWithProviders(<CardWithPush />);
    await user.click(screen.getByRole('button', { name: 'Действия оффера' }));
    fireEvent.click(screen.getByText('Публикация'));
    const item = screen.getByRole('menuitem', { name: 'Удалить' });
    await waitFor(() => expect(item).toHaveAttribute('data-disabled'));
    await user.click(item);
    expect(callsTo('POST', '/api/streams/11/offers/101/remove')).toBe(0);
    expect(screen.getByRole('button', { name: 'Выровнять доли', hidden: true })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Отменить', hidden: true })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'История', hidden: true })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Оффер', hidden: true })).toBeDisabled();
    release();
  });

  it.each([false, true])(
    'блокирует правки при незавершённой публикации (outcome_unknown=%s)',
    async (unknown) => {
      const stream = makeStreamView({
        dirty: true,
        share_sum_invalid: true,
        offers: [
          makeOfferRow(),
          makeOfferRow({ offer_id: 102, pinned: true }),
          makeOfferRow({ offer_id: 103, status: 'removed' }),
        ],
      });
      const { user, rerender } = renderWithProviders(<StreamCard stream={stream} />);
      await user.click(screen.getAllByRole('button', { name: 'Действия оффера' })[0]);
      rerender(
        <StreamCard
          stream={{
            ...stream,
            push: {
              status: 'pending',
              outcome_unknown: unknown,
              settling_until: null,
              started_at: '2026-11-28T12:00:00Z',
            },
          }}
        />,
      );
      expect(screen.getByRole('menuitem', { name: 'Закрепить' })).toHaveAttribute('data-disabled');
      expect(screen.getByRole('menuitem', { name: 'Удалить' })).toHaveAttribute('data-disabled');
      for (const name of [
        'Закрепить',
        'Открепить',
        'Удалить',
        'Вернуть',
        'Действия оффера',
        'Оффер',
        'Добавить',
        'Выровнять доли',
      ]) {
        for (const button of screen.getAllByRole('button', { name, hidden: true }))
          expect(button).toBeDisabled();
      }
      expect(screen.getByRole('button', { name: 'История', hidden: true })).toBeEnabled();
    },
  );

  it('сохраняет недоступный пункт возврата с пояснением в меню', async () => {
    const { user } = renderWithProviders(
      <StreamCard
        stream={makeStreamView({ offers: [makeOfferRow({ status: 'removed', in_catalog: false })] })}
      />,
    );
    await user.click(screen.getByRole('button', { name: 'Действия оффера' }));
    expect(screen.getByRole('menuitem', { name: /Вернуть/ })).toHaveAttribute('data-disabled');
    expect(screen.getByRole('menuitem', { name: /Вернуть/ })).toHaveTextContent('Оффера нет в каталоге');
  });

  it.each([
    ['unpin', makeOfferRow({ pinned: true }), 'Открепить'],
    ['restore', makeOfferRow({ status: 'removed' }), 'Вернуть'],
  ])('отправляет %s', async (action, row, label) => {
    const { user } = renderWithProviders(<StreamCard stream={makeStreamView({ offers: [row] })} />);
    await user.click(screen.getByRole('button', { name: label }));
    expect(callsTo('POST', `/api/streams/11/offers/101/${action}`)).toBe(1);
  });

  it('показывает предупреждение при возврате', async () => {
    server.use(
      http.post('/api/streams/11/offers/101/restore', () =>
        HttpResponse.json(
          makeStreamMutationResult({
            notices: [{ code: 'all_pinned_new_zero', level: 'warning', text: 'Все закреплены' }],
          }),
        ),
      ),
    );
    const { user } = renderWithProviders(
      <StreamCard stream={makeStreamView({ offers: [makeOfferRow({ status: 'removed' })] })} />,
    );
    await user.click(screen.getByRole('button', { name: 'Вернуть' }));
    expect((await screen.findByText('Все закреплены')).closest('[data-sonner-toast]')).toHaveAttribute(
      'data-type',
      'warning',
    );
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
