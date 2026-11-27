// Дымовые тесты стенда: на нём пишутся тесты всех фич.
import { screen, waitFor } from '@testing-library/react';
import { useLocation, useParams } from 'react-router';
import { describe, expect, it, vi } from 'vitest';

import { request } from '@/api/client';
import { ApiError } from '@/api/errors';
import { useCampaign, useSystemStatus } from '@/api/hooks';
import type { paths } from '@/api/types';

import { makeApiErrorBody, makeCampaignView, makeNotice, makeOfferRow, makeStreamView } from './factories';
import { callsTo, failWith } from './msw';
import { renderWithProviders } from './render';

type Method = 'get' | 'post' | 'put' | 'patch' | 'delete';

/** Все пары «метод путь» из схемы бэкенда. */
type Endpoint = {
  [P in keyof paths & string]: {
    [M in Method]: paths[P][M] extends object ? `${Uppercase<M>} ${P}` : never;
  }[Method];
}[keyof paths & string];

// `Record<Endpoint, …>`: новый эндпоинт в схеме без строки здесь не пройдёт `tsc`.
const ENDPOINTS: Record<Endpoint, { url: string; status?: number; body?: unknown }> = {
  'GET /health': { url: '/health' },
  'GET /health/ready': { url: '/health/ready' },
  'GET /metrics': { url: '/metrics' },
  'GET /api/offers': { url: '/api/offers?q=a' },
  'GET /api/offers/status': { url: '/api/offers/status' },
  'POST /api/offers/refresh': { url: '/api/offers/refresh' },
  'GET /api/catalog': { url: '/api/catalog' },
  'GET /api/campaigns': { url: '/api/campaigns?refresh=auto' },
  'POST /api/campaigns': {
    url: '/api/campaigns',
    status: 201,
    body: { name: 'Новая', geo: ['AU'], offer_id: 101 },
  },
  'GET /api/campaigns/{id}': { url: '/api/campaigns/7' },
  'POST /api/campaigns/{id}/fetch': { url: '/api/campaigns/7/fetch' },
  'POST /api/streams/{id}/offers': { url: '/api/streams/11/offers', body: { offer_id: 103 } },
  'POST /api/streams/{id}/offers/{offer_id}/remove': { url: '/api/streams/11/offers/101/remove' },
  'POST /api/streams/{id}/offers/{offer_id}/restore': { url: '/api/streams/11/offers/101/restore' },
  'POST /api/streams/{id}/offers/{offer_id}/pin': { url: '/api/streams/11/offers/101/pin' },
  'POST /api/streams/{id}/offers/{offer_id}/unpin': { url: '/api/streams/11/offers/101/unpin' },
  'POST /api/streams/{id}/normalize': { url: '/api/streams/11/normalize' },
  'POST /api/streams/{id}/cancel': { url: '/api/streams/11/cancel' },
  'POST /api/streams/{id}/push': { url: '/api/streams/11/push', body: {} },
  'POST /api/streams/{id}/push/recheck': { url: '/api/streams/11/push/recheck' },
  'GET /api/streams/{id}/events': { url: '/api/streams/11/events' },
  'GET /api/system/status': { url: '/api/system/status' },
  'GET /api/system/errors': { url: '/api/system/errors' },
  'POST /api/client-logs': { url: '/api/client-logs', status: 202, body: { entries: [] } },
};

function CampaignProbe() {
  const { id } = useParams();
  const { search } = useLocation();
  const { data, error } = useCampaign(Number(id));
  if (error) {
    return <p role="alert">{error.message}</p>;
  }
  return (
    <p>
      {data ? `Кампания ${data.id}: ${data.name}` : 'Загрузка'}
      {search}
    </p>
  );
}

function ProfileProbe() {
  const { data } = useSystemStatus();
  return <p>{data?.profile ?? 'Загрузка'}</p>;
}

describe('renderWithProviders', () => {
  it('рендерит компонент с хуком, параметрами адреса и MSW', async () => {
    renderWithProviders(<CampaignProbe />, { route: '/campaigns/7?tab=1', path: '/campaigns/:id' });

    expect(await screen.findByText('Кампания 7: Тестовая кампания?tab=1')).toBeInTheDocument();
  });

  it('даёт клиент без повторов с настройками приложения', async () => {
    failWith('GET', '/api/campaigns/:id', 0, 'network_error');
    const { queryClient } = renderWithProviders(<CampaignProbe />, {
      route: '/campaigns/7',
      path: '/campaigns/:id',
    });

    expect(await screen.findByRole('alert')).toHaveTextContent('Нет связи с сервером');
    expect(callsTo('GET', '/api/campaigns/7')).toBe(1);
    expect(queryClient.getDefaultOptions().queries?.refetchOnWindowFocus).toBe(false);
  });
});

describe('обработчики по умолчанию', () => {
  it.each(Object.entries(ENDPOINTS))('%s отвечает успехом', async (endpoint, { url, status, body }) => {
    const [method] = endpoint.split(' ');

    const response = await fetch(url, { method, body: body ? JSON.stringify(body) : undefined });

    expect(response.status).toBe(status ?? 200);
    if (response.status !== 202) {
      expect(await response.text()).not.toBe('');
    }
  });

  it('берут id из адреса', async () => {
    await expect(request('GET', '/api/campaigns/42')).resolves.toMatchObject({ id: 42 });
    await expect(request('POST', '/api/streams/77/cancel')).resolves.toMatchObject({ stream: { id: 77 } });
  });

  it('не пропускают неизвестный запрос в сеть', async () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => {});

    await expect(fetch('/api/unknown')).rejects.toThrow();

    expect(log).toHaveBeenCalledWith(expect.stringContaining('without a matching request handler'));
  });
});

describe('failWith', () => {
  it('возвращает тело ошибки с request_id запроса', async () => {
    failWith('POST', '/api/streams/:id/push', 409, 'push_conflict', {
      detail: 'Поток изменён в Keitaro',
      context: { offer_id: 5 },
    });

    const response = await fetch('/api/streams/11/push', {
      method: 'POST',
      headers: { 'X-Request-ID': 'abc' },
    });

    expect(response.status).toBe(409);
    expect(await response.json()).toEqual(
      makeApiErrorBody({
        code: 'push_conflict',
        detail: 'Поток изменён в Keitaro',
        request_id: 'abc',
        context: { offer_id: 5 },
      }),
    );
  });

  it('со статусом 0 имитирует обрыв сети', async () => {
    failWith('GET', '/api/catalog', 0, 'network_error');

    await expect(request('GET', '/api/catalog')).rejects.toBeInstanceOf(ApiError);
  });
});

describe('callsTo', () => {
  it('считает вызовы по методу и пути без строки запроса', async () => {
    await request('GET', '/api/campaigns/1');
    await request('GET', '/api/campaigns/2');
    await request('GET', '/api/campaigns?refresh=force');

    expect(callsTo('GET', '/api/campaigns/1')).toBe(1);
    expect(callsTo('GET', '/api/campaigns/:id')).toBe(2);
    expect(callsTo('GET', '/api/campaigns')).toBe(1);
    expect(callsTo('POST', '/api/campaigns')).toBe(0);
  });
});

// Два теста подряд: данные, обработчики и счётчик первого не видны второму.
describe('изоляция тестов', () => {
  it('первый наполняет кэш и подменяет ответ', async () => {
    failWith('GET', '/api/catalog', 502, 'keitaro_error');
    const { queryClient } = renderWithProviders(<ProfileProbe />);

    expect(await screen.findByText('fake')).toBeInTheDocument();
    expect(queryClient.getQueryCache().getAll()).toHaveLength(1);
    expect(callsTo('GET', '/api/system/status')).toBe(1);
  });

  it('второй начинает с чистого состояния', async () => {
    expect(callsTo('GET', '/api/system/status')).toBe(0);
    await expect(request('GET', '/api/catalog')).resolves.toBeDefined();

    const { queryClient } = renderWithProviders(<ProfileProbe />);

    expect(queryClient.getQueryData(['system'])).toBeUndefined();
    expect(screen.getByText('Загрузка')).toBeInTheDocument();
    await waitFor(() => expect(callsTo('GET', '/api/system/status')).toBe(1));
  });
});

describe('фабрики', () => {
  it('переопределяют поля, включая вложенные флаги изменений', () => {
    expect(makeOfferRow({ offer_id: 5, changed: { share: true } })).toMatchObject({
      offer_id: 5,
      name: 'Оффер 5',
      changed: { membership: false, pin: false, share: true },
    });
    expect(makeStreamView({ dirty: true }).dirty).toBe(true);
    expect(makeCampaignView({ streams: [] }).streams).toEqual([]);
    expect(makeNotice({ level: 'warning' }).level).toBe('warning');
    expect(makeApiErrorBody({ code: 'x' }).code).toBe('x');
  });
});
