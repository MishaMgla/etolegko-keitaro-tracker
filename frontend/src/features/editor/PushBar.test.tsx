import { screen, within, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';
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
    await waitFor(() => expect(screen.getByRole('button', { name: 'Push' })).toHaveFocus());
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

  it('показывает ошибку публикации и копирует полный код запроса', async () => {
    const requestId = '3f2a1b9c-1234-4567-8901-123456789abc';
    server.use(
      http.post('/api/streams/11/push', () =>
        HttpResponse.json(
          { detail: 'Поток изменён', code: 'push_conflict', request_id: requestId, errors: [], context: {} },
          { status: 409 },
        ),
      ),
    );
    const { user } = renderWithProviders(<StreamCard stream={makeStreamView({ dirty: true })} />);
    const copy = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue();
    await user.click(screen.getByRole('button', { name: 'Push' }));
    expect(await screen.findByText('Поток изменён')).toBeInTheDocument();
    expect(screen.getByText(/Код: 3f2a1b9c/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Скопировать код запроса' }));
    expect(copy).toHaveBeenCalledWith(requestId);
    copy.mockRestore();
  });
});
