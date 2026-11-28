import { act, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { LastKeitaroCall, SystemStatus } from '@/api/types';
import { formatDateTime } from '@/lib/format';
import { makeSystemStatus, TEST_TIME } from '@/test/factories';
import { callsTo, failWith, server } from '@/test/msw';
import { renderWithProviders } from '@/test/render';

import { SystemPage } from './SystemPage';

function makeCall(overrides: Partial<LastKeitaroCall> = {}): LastKeitaroCall {
  return {
    at: TEST_TIME,
    method: 'GET',
    path_template: '/campaigns/{id}',
    status: 200,
    duration_ms: 123.4,
    error: null,
    ...overrides,
  };
}

function respondWithStatus(overrides: Partial<SystemStatus> = {}) {
  server.use(http.get('/api/system/status', () => HttpResponse.json(makeSystemStatus(overrides))));
}

const card = (name: string) => screen.findByRole('group', { name });

afterEach(() => {
  vi.useRealTimers();
});

describe('SystemPage: статусы', () => {
  it('показывает состояние по данным бэкенда', async () => {
    respondWithStatus({
      version: '1.2.3',
      profile: 'emulator',
      keitaro_base_url: 'https://keitaro.test',
      migration_revision: '0007',
      last_keitaro_call: makeCall(),
      errors_24h: { backend: 2, frontend: 5 },
    });
    renderWithProviders(<SystemPage />);

    expect(await card('База данных')).toHaveTextContent('Доступна');
    expect(await card('Миграции')).toHaveTextContent('Ревизия 0007');
    expect(await card('Профиль')).toHaveTextContent('emulator');
    expect(await card('Профиль')).toHaveTextContent('https://keitaro.test');
    expect(await card('Версия')).toHaveTextContent('1.2.3');
    expect(await card('Ошибки за 24 часа')).toHaveTextContent('7Бэкенд: 2 · Фронт: 5');
    const keitaro = await card('Последний вызов Keitaro');
    expect(keitaro).toHaveTextContent('Успешно');
    expect(keitaro).toHaveTextContent('GET /campaigns/{id}');
    expect(keitaro).toHaveTextContent('HTTP 200 · 123 мс');
    expect(keitaro).toHaveTextContent(formatDateTime(TEST_TIME));
  });

  it('сообщает о недоступной БД и неизвестной ревизии', async () => {
    respondWithStatus({ db: 'unavailable', migration_revision: null });
    renderWithProviders(<SystemPage />);

    const db = await card('База данных');
    expect(db).toHaveTextContent('Недоступна');
    expect(within(db).getByTestId('status-indicator')).toHaveAttribute('data-tone', 'danger');
    expect(await card('Миграции')).toHaveTextContent('Ревизия неизвестна');
  });

  it.each<[string, LastKeitaroCall | null, string, string]>([
    ['200', makeCall(), 'success', 'Успешно'],
    ['406', makeCall({ status: 406, error: 'name is taken' }), 'warning', 'Запрос отклонён'],
    ['500', makeCall({ status: 500, error: 'boom' }), 'danger', 'Ошибка сервера'],
    ['сбой сети', makeCall({ status: null, error: 'ConnectError' }), 'danger', 'Нет ответа'],
    ['200 с мусором', makeCall({ error: 'не JSON' }), 'danger', 'Непригодный ответ'],
    ['нет вызова', null, 'neutral', 'Вызовов не было'],
  ])('индикатор Keitaro: %s', async (_case, call, tone, label) => {
    respondWithStatus({ last_keitaro_call: call });
    renderWithProviders(<SystemPage />);

    const keitaro = await card('Последний вызов Keitaro');
    expect(within(keitaro).getByTestId('status-indicator')).toHaveAttribute('data-tone', tone);
    expect(keitaro).toHaveTextContent(label);
    if (call?.error) {
      expect(keitaro).toHaveTextContent(call.error);
    }
  });

  it('обновляет состояние раз в 30 с', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderWithProviders(<SystemPage />);
    await card('Версия');
    expect(callsTo('GET', '/api/system/status')).toBe(1);
    respondWithStatus({ version: '0.2.0' });

    await act(() => vi.advanceTimersByTimeAsync(25_000));
    expect(callsTo('GET', '/api/system/status')).toBe(1);
    await act(() => vi.advanceTimersByTimeAsync(5_000));

    await vi.waitFor(async () => expect(await card('Версия')).toHaveTextContent('0.2.0'));
    expect(callsTo('GET', '/api/system/status')).toBe(2);
  });

  it('при ошибке показывает причину с кодом запроса и позволяет повторить', async () => {
    failWith('GET', '/api/system/status', 500, 'internal_error', {
      detail: 'Внутренняя ошибка',
      request_id: 'abcdef12-0000-4000-8000-000000000000',
    });
    const { user } = renderWithProviders(<SystemPage />);

    const title = await screen.findByText('Не удалось получить состояние');
    const alert = title.closest<HTMLElement>('[role="alert"]')!;
    expect(alert).toHaveTextContent('Внутренняя ошибка');
    expect(alert).toHaveTextContent('Код: abcdef12');

    server.resetHandlers();
    await user.click(within(alert).getByRole('button', { name: 'Повторить' }));

    expect(await card('Версия')).toHaveTextContent('0.1.0');
    expect(screen.queryByText('Не удалось получить состояние')).not.toBeInTheDocument();
  });

  it('при сбое обновления оставляет прежние данные', async () => {
    const { queryClient } = renderWithProviders(<SystemPage />);
    await card('Версия');
    failWith('GET', '/api/system/status', 500, 'internal_error');

    await act(() => queryClient.refetchQueries({ queryKey: ['system'] }));

    expect(await screen.findByText(/^Не удалось обновить состояние/)).toBeInTheDocument();
    expect(await card('Версия')).toHaveTextContent('0.1.0');
  });
});
