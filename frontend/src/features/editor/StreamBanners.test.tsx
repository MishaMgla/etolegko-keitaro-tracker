import { act, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { makeStreamView } from '@/test/factories';
import { callsTo } from '@/test/msw';
import { renderWithProviders } from '@/test/render';
import { StreamBanners } from './StreamBanners';

const pending = {
  status: 'pending' as const,
  outcome_unknown: true,
  settling_until: null,
  started_at: '2026-11-28T12:00:00Z',
};

describe('баннеры потока', () => {
  it('показывает причины, сумму и ошибку', () => {
    const { rerender } = renderWithProviders(
      <StreamBanners
        stream={makeStreamView({
          readonly_reason: 'has_duplicates',
          share_sum_invalid: true,
          active_share_sum: 90,
          last_push_error: { code: 'error', detail: 'Ошибка оффера' },
        })}
      />,
    );
    expect(screen.getByText(/повторяющиеся офферы/)).toBeInTheDocument();
    expect(screen.getByText(/90%/)).toBeInTheDocument();
    expect(screen.getByText('Ошибка оффера')).toBeInTheDocument();
    for (const reason of ['deleted_in_keitaro', 'campaign_deleted', 'invalid_remote_state'] as const) {
      rerender(<StreamBanners stream={makeStreamView({ readonly_reason: reason })} />);
      expect(screen.getByText('Только чтение')).toBeInTheDocument();
    }
  });
  it('получает потоки при конфликте', async () => {
    const { user } = renderWithProviders(
      <StreamBanners
        stream={makeStreamView({ last_push_error: { code: 'push_conflict', detail: 'Конфликт' } })}
      />,
      { route: '/campaigns/1', path: '/campaigns/:id' },
    );
    expect(screen.getByText('Поток изменён в Keitaro')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Получить потоки' }));
    await waitFor(() => expect(callsTo('POST', '/api/campaigns/1/fetch')).toBe(1));
  });
  it('повторяет проверку прерванной публикации', async () => {
    const { user } = renderWithProviders(<StreamBanners stream={makeStreamView({ push: pending })} />);
    expect(screen.getByText('Публикация прервана')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Проверить ещё раз' }));
    await waitFor(() => expect(callsTo('POST', '/api/streams/11/push/recheck')).toBe(1));
  });
  it('отсчитывает время проверки и предлагает повторить', () => {
    vi.useFakeTimers();
    try {
      const until = new Date(Date.now() + 2000).toISOString();
      renderWithProviders(
        <StreamBanners stream={makeStreamView({ push: { ...pending, settling_until: until } })} />,
      );
      expect(screen.getByText('Осталось: 2 сек.')).toBeInTheDocument();
      act(() => vi.advanceTimersByTime(1000));
      expect(screen.getByText('Осталось: 1 сек.')).toBeInTheDocument();
      act(() => vi.advanceTimersByTime(1000));
      expect(screen.getByText('Исход публикации неизвестен')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Проверить ещё раз' })).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});
