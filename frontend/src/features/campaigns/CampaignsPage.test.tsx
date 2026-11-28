import { screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { makeCampaignList, makeCampaignListItem, TEST_REQUEST_ID } from '@/test/factories';
import { callsTo, failWith, server } from '@/test/msw';
import { renderWithProviders } from '@/test/render';

import { CampaignsPage } from './CampaignsPage';

/** Отвечает на список кампаний и запоминает значения `refresh` из запросов. */
function serveList(respond: (refresh: string | null) => ReturnType<typeof makeCampaignList>) {
  const refreshes: (string | null)[] = [];
  server.use(
    http.get('/api/campaigns', ({ request }) => {
      const refresh = new URL(request.url).searchParams.get('refresh');
      refreshes.push(refresh);
      return HttpResponse.json(respond(refresh));
    }),
  );
  return refreshes;
}

const rowOf = async (name: string) => (await screen.findByRole('link', { name })).closest('tr')!;

describe('CampaignsPage', () => {
  it('показывает имя, ID, URL и ссылку в карточку', async () => {
    serveList(() =>
      makeCampaignList({
        items: [makeCampaignListItem({ id: 42, name: 'Лето', url: 'https://keitaro.test/summer' })],
      }),
    );
    renderWithProviders(<CampaignsPage />);

    const row = await rowOf('Лето');
    expect(within(row).getByRole('link', { name: 'Лето' })).toHaveAttribute('href', '/campaigns/42');
    expect(within(row).getByText('42')).toBeInTheDocument();
    expect(within(row).getByText('https://keitaro.test/summer')).toBeInTheDocument();
    expect(within(row).getByRole('button', { name: 'Скопировать URL кампании' })).toBeInTheDocument();
  });

  it('копирует URL кампании', async () => {
    const { user } = renderWithProviders(<CampaignsPage />);

    await user.click(await screen.findByRole('button', { name: 'Скопировать URL кампании' }));

    await expect(navigator.clipboard.readText()).resolves.toBe('https://keitaro.test/test-alias');
  });

  it('сообщает, что URL недоступен', async () => {
    serveList(() => makeCampaignList({ items: [makeCampaignListItem({ url: null })] }));
    renderWithProviders(<CampaignsPage />);

    expect(await screen.findByText('URL недоступен')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Скопировать URL кампании' })).not.toBeInTheDocument();
  });

  it('ставит бейджи по флагам', async () => {
    serveList(() =>
      makeCampaignList({
        items: [
          makeCampaignListItem({ id: 1, name: 'Своя', created_via_wrapper: true, synced: true }),
          makeCampaignListItem({ id: 2, name: 'Чужая', created_via_wrapper: false, synced: false }),
          makeCampaignListItem({
            id: 3,
            name: 'Пропавшая',
            created_via_wrapper: false,
            synced: true,
            deleted_in_keitaro: true,
          }),
        ],
      }),
    );
    renderWithProviders(<CampaignsPage />);

    const own = within(await rowOf('Своя'));
    expect(own.getByText('Создана в обёртке')).toBeInTheDocument();
    expect(own.getByText('Синхронизирована')).toBeInTheDocument();
    expect(own.queryByText('Удалена в Keitaro')).not.toBeInTheDocument();

    const imported = within(await rowOf('Чужая'));
    expect(imported.queryByText('Создана в обёртке')).not.toBeInTheDocument();
    expect(imported.queryByText('Синхронизирована')).not.toBeInTheDocument();
    expect(imported.queryByText('Удалена в Keitaro')).not.toBeInTheDocument();

    const deleted = within(await rowOf('Пропавшая'));
    expect(deleted.getByText('Удалена в Keitaro')).toBeInTheDocument();
    expect(deleted.queryByText('Создана в обёртке')).not.toBeInTheDocument();
  });

  it('открывается с refresh=auto, а «Обновить» запрашивает refresh=force и показывает новый список', async () => {
    const refreshes = serveList((refresh) =>
      makeCampaignList({
        items: [makeCampaignListItem({ name: refresh === 'force' ? 'Свежая' : 'Из кэша' })],
      }),
    );
    const { user } = renderWithProviders(<CampaignsPage />);
    await screen.findByRole('link', { name: 'Из кэша' });
    expect(refreshes).toEqual(['auto']);

    await user.click(screen.getByRole('button', { name: 'Обновить' }));

    expect(await screen.findByRole('link', { name: 'Свежая' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Из кэша' })).not.toBeInTheDocument();
    expect(refreshes).toEqual(['auto', 'force']);
  });

  it('не отправляет второй запрос, пока идёт обновление', async () => {
    const { user } = renderWithProviders(<CampaignsPage />);
    await screen.findByRole('table', { name: 'Кампании' });
    let release = () => {};
    const gate = new Promise<void>((resolve) => (release = resolve));
    server.use(
      http.get('/api/campaigns', async () => {
        await gate;
        return HttpResponse.json(makeCampaignList());
      }),
    );
    const button = screen.getByRole('button', { name: 'Обновить' });

    await user.click(button);
    await waitFor(() => expect(button).toHaveAttribute('aria-disabled', 'true'));
    await user.click(button);
    release();

    await waitFor(() => expect(button).toHaveAttribute('aria-disabled', 'false'));
    expect(callsTo('GET', '/api/campaigns')).toBe(2);
  });

  it('при ошибке обновления оставляет список и показывает toast с кодом запроса', async () => {
    const { user } = renderWithProviders(<CampaignsPage />);
    await screen.findByRole('table', { name: 'Кампании' });
    failWith('GET', '/api/campaigns', 500, 'internal_error', {
      detail: 'Сбой сервера',
      request_id: TEST_REQUEST_ID,
    });

    await user.click(screen.getByRole('button', { name: 'Обновить' }));

    expect(await screen.findByText('Сбой сервера')).toBeInTheDocument();
    expect(screen.getByText('Код: 0f8fad5b')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Тестовая кампания' })).toBeInTheDocument();
  });

  it('ведёт на создание кампании', () => {
    renderWithProviders(<CampaignsPage />);

    expect(screen.getByRole('link', { name: 'Создать' })).toHaveAttribute('href', '/create');
  });

  it('показывает плашку, если список устарел', async () => {
    serveList(() => makeCampaignList({ stale: true, stale_reason: 'Keitaro не отвечает' }));
    renderWithProviders(<CampaignsPage />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Список может быть устаревшим');
    expect(alert).toHaveTextContent('Причина: Keitaro не отвечает');
    // Кэш при этом виден.
    expect(screen.getByRole('link', { name: 'Тестовая кампания' })).toBeInTheDocument();
  });

  it('не показывает плашку для свежего списка', async () => {
    renderWithProviders(<CampaignsPage />);

    await screen.findByRole('table', { name: 'Кампании' });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('сообщает о пустом списке', async () => {
    serveList(() => makeCampaignList({ items: [] }));
    renderWithProviders(<CampaignsPage />);

    expect(await screen.findByText('Кампаний пока нет.')).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
  });

  it('при ошибке загрузки показывает причину с кодом запроса и даёт повторить', async () => {
    failWith('GET', '/api/campaigns', 500, 'internal_error', {
      detail: 'Сбой сервера',
      request_id: TEST_REQUEST_ID,
    });
    const { user } = renderWithProviders(<CampaignsPage />);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Не удалось загрузить список кампаний');
    expect(alert).toHaveTextContent('Сбой сервера');
    expect(alert).toHaveTextContent('Код: 0f8fad5b');

    server.resetHandlers();
    await user.click(screen.getByRole('button', { name: 'Повторить' }));

    expect(await screen.findByRole('link', { name: 'Тестовая кампания' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
