import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { AppRoutes } from '@/routes';
import { callsTo, failWith } from '@/test/msw';
import { renderWithProviders } from '@/test/render';

function renderApp(route = '/') {
  // `Layout` сам рендерит <Toaster />.
  return renderWithProviders(<AppRoutes />, { route, toaster: false });
}

const pageTitle = (name: string) => screen.getByRole('heading', { level: 1, name });

describe('Layout', () => {
  it('переключает страницы по ссылкам навигации', async () => {
    const { user } = renderApp();
    const nav = screen.getByRole('navigation', { name: 'Основная навигация' });
    const link = (name: string) => within(nav).getByRole('link', { name });

    expect(pageTitle('Кампании')).toBeInTheDocument();
    expect(link('Кампании')).toHaveAttribute('aria-current', 'page');

    await user.click(link('Создать'));
    expect(pageTitle('Создать кампанию')).toBeInTheDocument();
    expect(link('Создать')).toHaveAttribute('aria-current', 'page');
    expect(link('Кампании')).not.toHaveAttribute('aria-current');

    await user.click(link('Система'));
    expect(pageTitle('Система')).toBeInTheDocument();

    await user.click(link('Кампании'));
    expect(pageTitle('Кампании')).toBeInTheDocument();
  });

  it.each([
    ['/', 'Кампании'],
    ['/create', 'Создать кампанию'],
    ['/campaigns/1', 'Кампания'],
    ['/system', 'Система'],
    ['/нет-такой', 'Страница не найдена'],
  ])('по адресу %s открывает «%s» внутри общего макета', (route, title) => {
    renderApp(route);

    expect(pageTitle(title)).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: 'Основная навигация' })).toBeInTheDocument();
  });

  it('показывает профиль бэкенда', async () => {
    renderApp();

    expect(await screen.findByText('Профиль: fake')).toBeInTheDocument();
  });

  it('сообщает, что профиль недоступен', async () => {
    failWith('GET', '/api/system/status', 500, 'internal_error');
    renderApp();

    expect(await screen.findByText('Профиль: недоступен')).toBeInTheDocument();
  });

  it('подписывает область уведомлений по-русски', () => {
    renderApp();

    expect(screen.getByRole('region', { name: /^Уведомления/ })).toBeInTheDocument();
  });

  // OBS-6: макет и карточка не должны тянуть запросы, которые ходят в Keitaro.
  // `/` — страница списка кампаний (W2-10) и обязана запрашивать список; Layout сам по себе — нет.
  it.each(['/no-such-page', '/campaigns/1'])(
    'на %s не запрашивает список кампаний и справочники',
    async (route) => {
      renderApp(route);
      await screen.findByText('Профиль: fake');

      expect(callsTo('GET', '/api/catalog')).toBe(0);
      expect(callsTo('GET', '/api/campaigns')).toBe(0);
    },
  );
});
