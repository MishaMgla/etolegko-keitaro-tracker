import { screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import {
  makeCampaignView,
  makeFetchResponse,
  makeNotice,
  makeStreamView,
  TEST_REQUEST_ID,
} from '@/test/factories';
import { callsTo, failWith, server } from '@/test/msw';
import { renderWithProviders } from '@/test/render';

import { CampaignPage } from './CampaignPage';

function renderPage(route = '/campaigns/1') {
  return renderWithProviders(<CampaignPage />, { route, path: '/campaigns/:id' });
}

const title = (name: string) => screen.findByRole('heading', { level: 1, name });
const fetchButton = () => screen.getByRole('button', { name: 'Получить потоки' });
const streamNames = () => screen.getAllByRole('heading', { level: 2 }).map((item) => item.textContent);

describe('CampaignPage', () => {
  it('показывает шапку кампании без обращения к Fetch', async () => {
    renderPage();

    expect(await title('Тестовая кампания')).toBeInTheDocument();
    expect(screen.getByText('https://keitaro.test/test-alias')).toBeInTheDocument();
    expect(screen.getByText('Создана в обёртке')).toBeInTheDocument();
    expect(screen.getByText(/ID: 1 · Потоки получены: \d{2}\.11\.2026/)).toBeInTheDocument();
    expect(callsTo('POST', '/api/campaigns/:id/fetch')).toBe(0);
    // OBS-6: карточка не тянет список кампаний и справочники.
    expect(callsTo('GET', '/api/campaigns')).toBe(0);
    expect(callsTo('GET', '/api/catalog')).toBe(0);
  });

  it('копирует URL кампании', async () => {
    const { user } = renderPage();

    await user.click(await screen.findByRole('button', { name: 'Скопировать URL кампании' }));

    await expect(navigator.clipboard.readText()).resolves.toBe('https://keitaro.test/test-alias');
  });

  it('располагает потоки по позиции', async () => {
    server.use(
      http.get('/api/campaigns/:id', () =>
        HttpResponse.json(
          makeCampaignView({
            streams: [
              makeStreamView({ id: 3, name: 'Третий', position: 3 }),
              makeStreamView({ id: 1, name: 'Первый', position: 1 }),
              makeStreamView({ id: 2, name: 'Второй', position: 2 }),
            ],
          }),
        ),
      ),
    );
    renderPage();

    await title('Тестовая кампания');
    expect(streamNames()).toEqual(['Первый', 'Второй', 'Третий']);
  });

  it('сообщает, что потоков нет', async () => {
    server.use(http.get('/api/campaigns/:id', () => HttpResponse.json(makeCampaignView({ streams: [] }))));
    renderPage();

    expect(await screen.findByText('У кампании нет потоков.')).toBeInTheDocument();
  });

  it('«Получить потоки» отправляет Fetch и показывает обновлённую карточку и уведомления', async () => {
    server.use(
      http.post('/api/campaigns/:id/fetch', () =>
        HttpResponse.json(
          makeFetchResponse({
            campaign: makeCampaignView({
              name: 'Переименованная',
              streams: [makeStreamView({ id: 12, name: 'Новый поток' })],
            }),
            notices: [makeNotice({ level: 'warning', text: 'Доли пересчитаны после синхронизации' })],
          }),
        ),
      ),
    );
    const { user } = renderPage();
    await title('Тестовая кампания');

    await user.click(fetchButton());

    expect(await title('Переименованная')).toBeInTheDocument();
    expect(streamNames()).toEqual(['Новый поток']);
    expect(await screen.findByText('Доли пересчитаны после синхронизации')).toBeInTheDocument();
    expect(callsTo('POST', '/api/campaigns/1/fetch')).toBe(1);
    // Ответ Fetch ложится в кэш — повторного чтения карточки нет.
    expect(callsTo('GET', '/api/campaigns/1')).toBe(1);
  });

  it('не отправляет второй Fetch, пока идёт первый', async () => {
    let release = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    server.use(
      http.post('/api/campaigns/:id/fetch', async () => {
        await gate;
        return HttpResponse.json(makeFetchResponse());
      }),
    );
    const { user } = renderPage();
    await title('Тестовая кампания');

    await user.click(fetchButton());
    await waitFor(() => expect(fetchButton()).toHaveAttribute('aria-disabled', 'true'));
    await user.click(fetchButton());
    release();

    await waitFor(() => expect(fetchButton()).toHaveAttribute('aria-disabled', 'false'));
    expect(callsTo('POST', '/api/campaigns/1/fetch')).toBe(1);
  });

  it('при 409 sync_in_progress показывает toast с кодом запроса, карточка остаётся', async () => {
    failWith('POST', '/api/campaigns/:id/fetch', 409, 'sync_in_progress', {
      detail: 'Синхронизация уже идёт',
      request_id: TEST_REQUEST_ID,
    });
    const { user } = renderPage();
    await title('Тестовая кампания');

    await user.click(fetchButton());

    expect(await screen.findByText('Синхронизация уже идёт')).toBeInTheDocument();
    expect(screen.getByText('Код: 0f8fad5b')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 1, name: 'Тестовая кампания' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Скопировать код запроса' }));
    await expect(navigator.clipboard.readText()).resolves.toBe(TEST_REQUEST_ID);
  });

  it('при ошибке загрузки показывает причину с кодом запроса и даёт повторить', async () => {
    failWith('GET', '/api/campaigns/:id', 409, 'sync_in_progress', {
      detail: 'Синхронизация уже идёт',
      request_id: TEST_REQUEST_ID,
    });
    const { user } = renderPage();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Не удалось загрузить кампанию');
    expect(alert).toHaveTextContent('Синхронизация уже идёт');
    expect(alert).toHaveTextContent('Код: 0f8fad5b');
    expect(screen.getByRole('link', { name: 'К списку кампаний' })).toHaveAttribute('href', '/');

    server.resetHandlers();
    await user.click(screen.getByRole('button', { name: 'Повторить' }));

    expect(await title('Тестовая кампания')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it.each(['abc', '0', '-1', '1.5', '1e3'])('для адреса /campaigns/%s не делает запросов', (id) => {
    renderPage(`/campaigns/${id}`);

    expect(screen.getByText('Некорректный адрес кампании.')).toBeInTheDocument();
    expect(screen.queryByRole('status', { name: 'Загрузка кампании' })).not.toBeInTheDocument();
  });
});
