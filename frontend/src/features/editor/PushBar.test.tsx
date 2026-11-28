import { screen, within, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { makeStreamMutationResult, makeStreamView } from '@/test/factories';
import { callsTo, server } from '@/test/msw';
import { renderWithProviders } from '@/test/render';
import { StreamCard } from './StreamCard';

describe('публикация потока', () => {
  it('разрешает публикацию только изменённого потока с верной суммой', () => {
    const { rerender } = renderWithProviders(<StreamCard stream={makeStreamView()} />);
    expect(screen.getByRole('button', { name: 'Push' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Отменить' })).toBeDisabled();
    rerender(<StreamCard stream={makeStreamView({ dirty: true })} />);
    expect(screen.getByRole('button', { name: 'Push' })).toBeEnabled();
    rerender(<StreamCard stream={makeStreamView({ dirty: true, share_sum_invalid: true })} />);
    expect(screen.getByRole('button', { name: 'Push' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Отменить' })).toBeEnabled();
    rerender(<StreamCard stream={makeStreamView({ dirty: true, readonly_reason: 'campaign_deleted' })} />);
    expect(screen.getByRole('button', { name: 'Push' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Отменить' })).toBeDisabled();
    rerender(
      <StreamCard
        stream={makeStreamView({
          dirty: true,
          push: {
            status: 'pending',
            outcome_unknown: false,
            settling_until: null,
            started_at: '2026-11-28T12:00:00Z',
          },
        })}
      />,
    );
    expect(screen.getByRole('button', { name: 'Push' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Отменить' })).toBeDisabled();
  });

  it('подтверждает пустой поток и передаёт confirm_empty', async () => {
    let body: unknown;
    server.use(
      http.post('/api/streams/11/push', async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeStreamMutationResult());
      }),
    );
    const { user } = renderWithProviders(<StreamCard stream={makeStreamView({ dirty: true, offers: [] })} />);
    await user.click(screen.getByRole('button', { name: 'Push' }));
    let dialog = screen.getByRole('alertdialog');
    expect(within(dialog).getByText('Трафик этого потока некуда будет отправлять')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Отмена' }));
    expect(callsTo('POST', '/api/streams/11/push')).toBe(0);
    await user.click(screen.getByRole('button', { name: 'Push' }));
    dialog = screen.getByRole('alertdialog');
    await user.click(within(dialog).getByRole('button', { name: 'Опубликовать' }));
    await waitFor(() => expect(body).toEqual({ confirm_empty: true }));
  });

  it('блокирует действия потока во время публикации', async () => {
    let release!: () => void;
    server.use(
      http.post('/api/streams/11/push', async () => {
        await new Promise<void>((resolve) => {
          release = resolve;
        });
        return HttpResponse.json(makeStreamMutationResult());
      }),
    );
    const { user } = renderWithProviders(<StreamCard stream={makeStreamView({ dirty: true })} />);
    await user.click(screen.getByRole('button', { name: 'Push' }));
    await waitFor(() => expect(screen.getByRole('button', { name: /Push/ })).toBeDisabled());
    expect(screen.getByRole('button', { name: 'Отменить' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'История' })).toBeDisabled();
    expect(screen.getAllByRole('button', { name: 'Удалить' })[0]).toBeDisabled();
    release();
  });
});
