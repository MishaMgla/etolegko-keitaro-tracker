import { fireEvent, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { CreateCampaignIn } from '@/api/types';
import { makeCampaignCreated, makeCampaignView, makeCatalog } from '@/test/factories';
import { callsTo, failWith, server } from '@/test/msw';
import { renderWithProviders } from '@/test/render';

import { CreateCampaignPage } from './CreateCampaignPage';

const CATALOG = makeCatalog({
  domains: [
    { id: 1, name: 'first.test' },
    { id: 4, name: 'second.test' },
  ],
});

function mockCatalog(catalog = CATALOG) {
  server.use(http.get('/api/catalog', () => HttpResponse.json(catalog)));
}

/** Подменяет создание и запоминает тела запросов; `gate` задерживает ответ. */
function mockCreate(gate: Promise<void> = Promise.resolve()) {
  const bodies: CreateCampaignIn[] = [];
  server.use(
    http.post('/api/campaigns', async ({ request }) => {
      const body = (await request.json()) as CreateCampaignIn;
      bodies.push(body);
      await gate;
      const campaign = makeCampaignView({ id: 77, name: body.name, url: 'https://keitaro.test/new-alias' });
      return HttpResponse.json(makeCampaignCreated({ campaign }), { status: 201 });
    }),
  );
  return bodies;
}

function setup() {
  const view = renderWithProviders(<CreateCampaignPage />, { route: '/create' });
  const { user } = view;

  const nameInput = () => screen.getByRole('textbox', { name: 'Имя' });
  const geoButton = () => screen.getByRole('button', { name: 'Гео' });
  const offerButton = () => screen.getByRole('button', { name: 'Оффер' });
  const submitButton = () => screen.getByRole('button', { name: 'Создать' });
  const openAdvanced = () => user.click(screen.getByRole('button', { name: 'Дополнительно' }));
  const select = (name: string) => screen.getByRole('combobox', { name });

  /** Заполняет три обязательных поля так, как это делает пользователь. */
  async function fill(name = 'Новая кампания') {
    await user.type(nameInput(), name);
    await user.click(geoButton());
    await user.click(await screen.findByRole('option', { name: /Австралия/ }));
    await user.keyboard('{Escape}');
    await user.click(offerButton());
    await user.type(screen.getByRole('combobox', { name: 'Поиск оффера' }), '103');
    await user.click(await screen.findByRole('option', { name: /Оффер 103/ }));
  }

  /** Ждёт, пока значения по умолчанию из каталога окажутся в форме. */
  async function waitForCatalog() {
    await openAdvanced();
    await waitFor(() => expect(select('Домен')).toHaveValue('1'));
    await openAdvanced();
  }

  return {
    ...view,
    nameInput,
    geoButton,
    offerButton,
    submitButton,
    openAdvanced,
    select,
    fill,
    waitForCatalog,
  };
}

describe('CreateCampaignPage: форма', () => {
  it('на пустой отправке показывает ошибки у трёх полей и не обращается к API', async () => {
    const { user, nameInput, geoButton, offerButton, submitButton } = setup();

    await user.click(submitButton());

    expect(await screen.findByText('Введите имя кампании')).toBeInTheDocument();
    expect(nameInput()).toHaveAccessibleDescription('Введите имя кампании');
    expect(screen.getByRole('group', { name: 'Гео' })).toHaveAccessibleDescription(
      'Выберите хотя бы одну страну',
    );
    expect(screen.getByRole('group', { name: 'Оффер' })).toHaveAccessibleDescription('Выберите оффер');
    for (const field of [nameInput(), geoButton(), offerButton()]) {
      expect(field).toHaveAttribute('aria-invalid', 'true');
    }
    expect(callsTo('POST', '/api/campaigns')).toBe(0);
  });

  it('не принимает имя из одних пробелов, а лишние пробелы обрезает', async () => {
    const bodies = mockCreate();
    const { user, nameInput, submitButton, fill } = setup();
    await fill('   ');

    await user.click(submitButton());
    expect(await screen.findByText('Введите имя кампании')).toBeInTheDocument();
    expect(callsTo('POST', '/api/campaigns')).toBe(0);

    await user.type(nameInput(), 'Акция  ');
    await user.click(submitButton());
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ name: 'Акция', geo: ['AU'], offer_id: 103 });
  });
});

describe('CreateCampaignPage: «Дополнительно»', () => {
  it('подставляет значения по умолчанию и отправляет изменённый домен', async () => {
    mockCatalog();
    const bodies = mockCreate();
    const { user, submitButton, openAdvanced, select, fill } = setup();
    await fill();
    await openAdvanced();

    await waitFor(() => expect(select('Домен')).toHaveValue('1'));
    expect(select('Группа')).toHaveValue('2');
    expect(select('Источник трафика')).toHaveValue('3');
    expect(screen.queryByText(/по умолчанию/)).not.toBeInTheDocument();

    await user.selectOptions(select('Домен'), 'second.test');
    // Свёрнутый блок не теряет выбор.
    await openAdvanced();
    await user.click(submitButton());

    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({
      name: 'Новая кампания',
      geo: ['AU'],
      offer_id: 103,
      domain_id: 4,
      group_id: 2,
      traffic_source_id: 3,
    });
  });

  it('подсказывает, если значения по умолчанию нет, и принимает выбор', async () => {
    mockCatalog(makeCatalog({ defaults: { domain_id: 1, group_id: null } }));
    const bodies = mockCreate();
    const { user, submitButton, openAdvanced, select, fill } = setup();

    expect(await screen.findByText(/Не для всех полей есть значение по умолчанию/)).toBeInTheDocument();
    await openAdvanced();
    expect(select('Группа')).toHaveValue('');
    expect(select('Источник трафика')).toHaveValue('');
    expect(screen.getAllByText('Значение по умолчанию не задано.')).toHaveLength(2);

    await user.selectOptions(select('Группа'), 'Основная группа');
    await fill();
    await user.click(submitButton());

    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ domain_id: 1, group_id: 2 });
    expect(bodies[0]).not.toHaveProperty('traffic_source_id');
  });

  it('при недоступных справочниках позволяет повторить загрузку и создать без них', async () => {
    failWith('GET', '/api/catalog', 502, 'keitaro_unavailable', { detail: 'Keitaro недоступен.' });
    const bodies = mockCreate();
    const { user, submitButton, openAdvanced, select, fill } = setup();

    expect(await screen.findByText(/Не удалось загрузить домены.*Keitaro недоступен/)).toBeInTheDocument();
    await fill();
    await user.click(submitButton());
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({ name: 'Новая кампания', geo: ['AU'], offer_id: 103 });

    server.resetHandlers();
    mockCatalog();
    await user.click(screen.getByRole('button', { name: 'Повторить загрузку' }));
    await openAdvanced();
    await waitFor(() => expect(select('Домен')).toHaveValue('1'));
    expect(screen.queryByText(/Не удалось загрузить/)).not.toBeInTheDocument();
  });
});

describe('CreateCampaignPage: отправка', () => {
  it('блокирует кнопку на время запроса: двойной клик создаёт одну кампанию', async () => {
    let release = () => {};
    mockCreate(new Promise<void>((resolve) => (release = resolve)));
    const { user, submitButton, fill, waitForCatalog } = setup();
    await waitForCatalog();
    await fill();

    await user.dblClick(submitButton());

    await waitFor(() => expect(callsTo('POST', '/api/campaigns')).toBe(1));
    expect(submitButton()).toBeDisabled();
    // Отправка мимо кнопки тоже не уходит вторым запросом.
    fireEvent.submit(screen.getByRole('form', { name: 'Новая кампания' }));
    release();

    await waitFor(() => expect(submitButton()).toBeEnabled());
    expect(callsTo('POST', '/api/campaigns')).toBe(1);
  });
});
