import { fireEvent, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { expect, it } from 'vitest';

import { makeEventsPage, makeStreamEvent } from '@/test/factories';
import { callsTo, server } from '@/test/msw';
import { renderWithProviders } from '@/test/render';

import { HistorySheet } from './HistorySheet';

it('загружает историю при открытии и следующую страницу при прокрутке', async () => {
  const cursors: (string | null)[] = [];
  server.use(
    http.get('/api/streams/11/events', ({ request }) => {
      const cursor = new URL(request.url).searchParams.get('cursor');
      cursors.push(cursor);
      return HttpResponse.json(
        cursor
          ? makeEventsPage({ items: [makeStreamEvent({ id: 2, scope: 'published', kind: 'push' })] })
          : makeEventsPage({ next_cursor: 7 }),
      );
    }),
  );
  const { rerender } = renderWithProviders(
    <HistorySheet streamId={11} open={false} onOpenChange={() => {}} />,
  );
  expect(callsTo('GET', '/api/streams/11/events')).toBe(0);
  rerender(<HistorySheet streamId={11} open onOpenChange={() => {}} />);
  const draft = await screen.findByRole('heading', { name: 'Черновик' });
  expect(await within(draft.parentElement!).findByText('Оффер 101: 50 → 34')).toBeInTheDocument();
  const scroll = draft.parentElement!.parentElement!;
  Object.defineProperties(scroll, {
    scrollHeight: { value: 1000 },
    clientHeight: { value: 200 },
    scrollTop: { value: 700, writable: true },
  });
  fireEvent.scroll(scroll);
  expect(cursors).toEqual([null]);
  scroll.scrollTop = 751;
  fireEvent.scroll(scroll);
  const published = screen.getByRole('heading', { name: 'Опубликовано' });
  expect(await within(published.parentElement!).findByText(/Опубликовано ·/)).toBeInTheDocument();
  expect(cursors).toEqual([null, '7']);
});
