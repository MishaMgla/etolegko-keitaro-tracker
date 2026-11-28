import { screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { callsTo, server } from '@/test/msw';

import {
  makeCampaignView,
  makeNotice,
  makeOfferRow,
  makeStreamMutationResult,
  makeStreamView,
} from '@/test/factories';
import { createTestQueryClient, renderWithProviders } from '@/test/render';
import { queryKeys, useCampaign } from '@/api/hooks';

import { StreamCard } from './StreamCard';

const card = (name = 'Офферы') => screen.getByRole('region', { name });

const redirectStream = makeStreamView({
  name: 'Гео-фильтр',
  position: 1,
  schema: 'redirect',
  is_offer_stream: false,
  active_share_sum: 0,
  offers: [],
});

describe('StreamCard', () => {
  it('не офферный поток — строка без таблицы с пояснением', () => {
    renderWithProviders(<StreamCard stream={redirectStream} />);

    const region = within(card('Гео-фильтр'));
    expect(region.getByRole('heading', { level: 2, name: 'Гео-фильтр' })).toBeInTheDocument();
    expect(region.getByText('Позиция: 1 · Схема: redirect')).toBeInTheDocument();
    expect(region.getByText('Содержимое не редактируется')).toBeInTheDocument();
    expect(region.queryByRole('table')).not.toBeInTheDocument();
  });

  it('офферный поток показывает шапку и строки офферов в порядке ответа', () => {
    const stream = makeStreamView({
      offers: [makeOfferRow({ offer_id: 205, name: 'Бета' }), makeOfferRow({ offer_id: 101, name: 'Альфа' })],
    });
    renderWithProviders(<StreamCard stream={stream} />);

    expect(screen.getByText('Позиция: 2 · Схема: landings')).toBeInTheDocument();
    expect(screen.queryByText('Содержимое не редактируется')).not.toBeInTheDocument();
    const table = screen.getByRole('table', { name: 'Офферы потока «Офферы»' });
    const [header, ...rows] = within(table).getAllByRole('row');
    expect(
      within(header)
        .getAllByRole('columnheader')
        .map((cell) => cell.textContent),
    ).toEqual(['ID', 'Название', 'Страны', 'Доля, %', 'Статус', 'Действия']);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent('Бета');
    expect(rows[1]).toHaveTextContent('Альфа');
  });

  it('офферный поток без строк — таблица-пустышка', () => {
    renderWithProviders(<StreamCard stream={makeStreamView({ offers: [], active_share_sum: 0 })} />);

    const table = screen.getByRole('table');
    expect(within(table).getByRole('columnheader', { name: 'Доля, %' })).toBeInTheDocument();
    expect(within(table).getByRole('cell', { name: 'В потоке нет офферов.' })).toBeInTheDocument();
  });

  it('изменённый поток — «Есть изменения: 2» и жёлтый фон', () => {
    renderWithProviders(<StreamCard stream={makeStreamView({ dirty: true, changes_count: 2 })} />);

    expect(screen.getByText('Есть изменения: 2')).toBeInTheDocument();
    expect(card()).toHaveClass('bg-yellow-50');
    expect(card()).not.toHaveClass('bg-card');
  });

  it('изменены только доли — поток жёлтый, хотя изменённых строк нет', () => {
    const stream = makeStreamView({ dirty: true, changes_count: 0, shares_changed: true });
    renderWithProviders(<StreamCard stream={stream} />);

    expect(screen.getByText('Есть изменения: 0')).toBeInTheDocument();
    expect(card()).toHaveClass('bg-yellow-50');
  });

  it('поток без изменений — без бейджа и жёлтого фона', () => {
    renderWithProviders(<StreamCard stream={makeStreamView()} />);

    expect(screen.queryByText(/Есть изменения/)).not.toBeInTheDocument();
    expect(card()).not.toHaveClass('bg-yellow-50');
  });

  it.each([
    ['офферного', makeStreamView()],
    ['не офферного', redirectStream],
  ])('рендерит переданные слоты %s потока в порядке: действия, баннеры, низ', (_, stream) => {
    renderWithProviders(
      <StreamCard
        stream={stream}
        actionsSlot={<button type="button">Действие</button>}
        bannersSlot={<p>Баннер</p>}
        footerSlot={<p>Низ карточки</p>}
      />,
    );

    const region = within(card(stream.name));
    const slots = [
      region.getByRole('button', { name: 'Действие' }),
      region.getByText('Баннер'),
      region.getByText('Низ карточки'),
    ];
    expect(slots[0].compareDocumentPosition(slots[1])).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(slots[1].compareDocumentPosition(slots[2])).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it('показывает действия активных офферов', () => {
    renderWithProviders(<StreamCard stream={makeStreamView()} />);

    expect(screen.getAllByRole('button', { name: 'Удалить' })).toHaveLength(2);
  });
  it('управляет выравниванием и отменой изменений', async () => {
    const { user, rerender } = renderWithProviders(<StreamCard stream={makeStreamView()} />);
    expect(screen.queryByRole('button', { name: 'Выровнять доли' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Отменить' })).toBeDisabled();
    rerender(<StreamCard stream={makeStreamView({ dirty: true, share_sum_invalid: true })} />);
    await user.click(screen.getByRole('button', { name: 'Выровнять доли' }));
    expect(callsTo('POST', '/api/streams/11/normalize')).toBe(1);
    await user.click(screen.getByRole('button', { name: 'Отменить' }));
    expect(callsTo('POST', '/api/streams/11/cancel')).toBe(1);
  });

  it('после отмены показывает поток без изменений', async () => {
    server.use(
      http.post('/api/streams/11/cancel', () =>
        HttpResponse.json(makeStreamMutationResult({ stream: makeStreamView({ dirty: false }) })),
      ),
    );
    const client = createTestQueryClient();
    client.setQueryData(
      queryKeys.campaign(1),
      makeCampaignView({ streams: [makeStreamView({ dirty: true })] }),
    );
    function CachedCard() {
      const campaign = useCampaign(1);
      return campaign.data ? <StreamCard stream={campaign.data.streams[0]} /> : null;
    }
    const { user } = renderWithProviders(<CachedCard />, { queryClient: client });
    await user.click(screen.getByRole('button', { name: 'Отменить' }));
    expect(await screen.findByRole('button', { name: 'Отменить' })).toBeDisabled();
    expect(card()).not.toHaveClass('bg-yellow-50');
  });

  it('показывает предупреждение ответа как жёлтый toast', async () => {
    server.use(
      http.post('/api/streams/11/normalize', () =>
        HttpResponse.json(
          makeStreamMutationResult({
            notices: [makeNotice({ code: 'all_pinned_new_zero', level: 'warning', text: 'Все закреплены' })],
          }),
        ),
      ),
    );
    const { user } = renderWithProviders(<StreamCard stream={makeStreamView({ share_sum_invalid: true })} />);
    await user.click(screen.getByRole('button', { name: 'Выровнять доли' }));
    expect((await screen.findByText('Все закреплены')).closest('[data-sonner-toast]')).toHaveAttribute(
      'data-type',
      'warning',
    );
  });

  it('блокирует все действия потока во время мутации', async () => {
    let release!: () => void;
    server.use(
      http.post('/api/streams/11/normalize', async () => {
        await new Promise<void>((resolve) => {
          release = resolve;
        });
        return HttpResponse.json(makeStreamMutationResult());
      }),
    );
    const { user } = renderWithProviders(
      <StreamCard stream={makeStreamView({ dirty: true, share_sum_invalid: true })} />,
    );
    await user.click(screen.getByRole('button', { name: 'Выровнять доли' }));
    expect(screen.getByRole('button', { name: 'Оффер' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'История' })).toBeDisabled();
    expect(screen.getAllByRole('button', { name: 'Удалить' })[0]).toBeDisabled();
    release();
  });

  it.each(['escape', 'close'])('возвращает фокус после закрытия истории: %s', async (method) => {
    const { user } = renderWithProviders(<StreamCard stream={makeStreamView()} />);
    const trigger = screen.getByRole('button', { name: 'История' });
    await user.click(trigger);
    const dialog = await screen.findByRole('dialog', { name: 'История' });
    if (method === 'escape') await user.keyboard('{Escape}');
    else await user.click(within(dialog).getByRole('button', { name: 'Закрыть' }));
    await vi.waitFor(() => expect(trigger).toHaveFocus());
  });

  it('открывает историю потока', async () => {
    const { user } = renderWithProviders(<StreamCard stream={makeStreamView()} />);
    await user.click(screen.getByRole('button', { name: 'История' }));
    expect(await screen.findByRole('dialog', { name: 'История' })).toBeInTheDocument();
  });
});
