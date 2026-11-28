import { fireEvent, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import type { CreateCampaignIn } from '@/api/types';
import {
  makeApiErrorBody,
  makeCampaignCreated,
  makeCampaignView,
  makeCatalog,
  TEST_REQUEST_ID,
} from '@/test/factories';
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
    expect(nameInput()).toHaveFocus();
    expect(screen.getByRole('group', { name: 'Гео' })).toHaveAccessibleDescription(
      'Выберите хотя бы одну страну',
    );
    expect(screen.getByRole('group', { name: 'Оффер' })).toHaveAccessibleDescription('Выберите оффер');
    for (const field of [nameInput(), geoButton(), offerButton()]) {
      expect(field).toHaveAttribute('aria-invalid', 'true');
    }
    expect(callsTo('POST', '/api/campaigns')).toBe(0);
  });

  it('позволяет открыть выбор гео с клавиатуры', async () => {
    const { user, nameInput, geoButton } = setup();
    await user.tab();
    expect(nameInput()).toHaveFocus();
    await user.tab();
    expect(geoButton()).toHaveFocus();
    await user.keyboard('{Enter}');
    expect(await screen.findByRole('option', { name: /Австралия/ })).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(geoButton()).toHaveFocus();
  });

  it('переводит фокус на первое незаполненное поле выбора', async () => {
    const { user, nameInput, geoButton, submitButton } = setup();
    await user.type(nameInput(), 'Кампания');
    await user.click(submitButton());
    await waitFor(() => expect(geoButton()).toHaveFocus());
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

  it('позволяет создать кампанию, когда справочники недоступны', async () => {
    failWith('GET', '/api/catalog', 502, 'keitaro_unavailable', { detail: 'Keitaro недоступен.' });
    const bodies = mockCreate();
    const { user, submitButton, fill } = setup();
    expect(await screen.findByText(/Не удалось загрузить домены.*Keitaro недоступен/)).toBeInTheDocument();
    await fill();

    await user.click(submitButton());

    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toEqual({ name: 'Новая кампания', geo: ['AU'], offer_id: 103 });
  });

  it('позволяет повторить загрузку справочников', async () => {
    failWith('GET', '/api/catalog', 502, 'keitaro_unavailable');
    const { user, openAdvanced, select } = setup();
    await screen.findByText(/Не удалось загрузить домены/);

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

    expect(await screen.findByRole('heading', { name: 'Кампания создана' })).toBeInTheDocument();
    expect(callsTo('POST', '/api/campaigns')).toBe(1);
  });
});

describe('CreateCampaignPage: успех', () => {
  it('показывает URL с копированием и ссылку в редактор', async () => {
    mockCreate();
    const { user, submitButton, fill } = setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText');
    await fill('Летняя акция');

    await user.click(submitButton());

    expect(await screen.findByRole('heading', { name: 'Кампания создана' })).toBeInTheDocument();
    expect(screen.getByText('Летняя акция')).toBeInTheDocument();
    expect(screen.getByText('https://keitaro.test/new-alias')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Открыть в редакторе' })).toHaveAttribute(
      'href',
      '/campaigns/77',
    );
    expect(screen.queryByRole('form')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Скопировать URL' }));
    expect(writeText).toHaveBeenCalledWith('https://keitaro.test/new-alias');
    // Открытие карточки берёт кампанию из кэша — запросов за ней не было.
    expect(callsTo('GET', '/api/campaigns/:id')).toBe(0);
  });

  it('«Создать ещё одну» возвращает пустую форму', async () => {
    mockCatalog();
    mockCreate();
    const { user, nameInput, submitButton, openAdvanced, select, fill, waitForCatalog } = setup();
    await waitForCatalog();
    await fill();
    await openAdvanced();
    await user.selectOptions(select('Домен'), 'second.test');
    await user.click(submitButton());

    await user.click(await screen.findByRole('button', { name: 'Создать ещё одну' }));

    expect(nameInput()).toHaveValue('');
    expect(screen.queryByRole('list', { name: 'Выбранные страны' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Оффер' })).toHaveTextContent('Выберите оффер');
    expect(screen.queryByRole('combobox', { name: 'Домен' })).not.toBeInTheDocument();
    await openAdvanced();
    expect(select('Домен')).toHaveValue('1');
    expect(submitButton()).toBeEnabled();
    expect(callsTo('POST', '/api/campaigns')).toBe(1);
  });
});

describe('CreateCampaignPage: ошибки', () => {
  it('показывает ошибку 422 `geo.0` у поля гео и убирает её после изменения', async () => {
    failWith('POST', '/api/campaigns', 422, 'validation_error', {
      detail: 'Проверьте поля.',
      errors: [{ field: 'geo.0', message: 'Неизвестный код страны' }],
    });
    const { user, geoButton, submitButton, fill } = setup();
    await fill();

    await user.click(submitButton());

    const geo = screen.getByRole('group', { name: 'Гео' });
    await waitFor(() => expect(geo).toHaveAccessibleDescription('Неизвестный код страны'));
    expect(geoButton()).toHaveAttribute('aria-invalid', 'true');
    expect(geoButton()).toHaveFocus();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Убрать Австралия' }));
    await user.click(geoButton());
    await user.click(await screen.findByRole('option', { name: /Австрия/ }));
    await waitFor(() => expect(screen.queryByText('Неизвестный код страны')).not.toBeInTheDocument());
  });

  it('раскладывает ошибки по всем полям и раскрывает «Дополнительно»', async () => {
    mockCatalog();
    failWith('POST', '/api/campaigns', 422, 'validation_error', {
      errors: [
        { field: 'name', message: 'Имя занято' },
        { field: 'geo.0', message: 'Плохая страна' },
        { field: 'geo.1', message: 'Дубль страны' },
        { field: 'offer_id', message: 'Оффера нет в каталоге' },
        { field: 'traffic_source_id', message: 'Источник не найден' },
      ],
    });
    const { user, nameInput, submitButton, select, fill } = setup();
    await fill();

    await user.click(submitButton());

    await waitFor(() => expect(nameInput()).toHaveAccessibleDescription('Имя занято'));
    expect(screen.getByRole('group', { name: 'Гео' })).toHaveAccessibleDescription(
      'Плохая страна; Дубль страны',
    );
    expect(screen.getByRole('group', { name: 'Оффер' })).toHaveAccessibleDescription('Оффера нет в каталоге');
    expect(select('Источник трафика')).toHaveAccessibleDescription('Источник не найден');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('раскрывает дополнительные поля и фокусирует первое поле с ошибкой', async () => {
    mockCatalog();
    failWith('POST', '/api/campaigns', 422, 'validation_error', {
      errors: [{ field: 'domain_id', message: 'Домен не найден' }],
    });
    const { user, submitButton, select, fill } = setup();
    await fill();
    await user.click(submitButton());
    await waitFor(() => expect(select('Домен')).toHaveFocus());
  });

  it('ошибки без своего поля показывает общим блоком', async () => {
    failWith('POST', '/api/campaigns', 422, 'validation_error', {
      detail: 'Проверьте запрос.',
      errors: [
        { field: 'name', message: 'Имя занято' },
        { field: '', message: 'Тело запроса не разобрано' },
      ],
    });
    const { user, nameInput, submitButton, fill } = setup();
    await fill();

    await user.click(submitButton());

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Проверьте запрос.');
    expect(alert).toHaveTextContent('Тело запроса не разобрано');
    expect(alert).not.toHaveTextContent('Имя занято');
    expect(nameInput()).toHaveAccessibleDescription('Имя занято');
  });

  it.each([
    ['create_campaign', 'создание кампании'],
    ['create_flow_1', 'создание Flow 1'],
    ['create_flow_2', 'создание Flow 2'],
    ['save_local', 'сохранение в базе'],
  ])('показывает этап сбоя %s', async (step, label) => {
    failWith('POST', '/api/campaigns', 502, 'keitaro_error', { context: { step } });
    const { user, submitButton, fill } = setup();
    await fill();
    await user.click(submitButton());
    expect(await screen.findByRole('alert')).toHaveTextContent(`Этап: ${label}`);
  });

  it('на 502 показывает ID кампании, «откат не выполнен» и копирует полный request_id', async () => {
    server.use(
      http.post('/api/campaigns', () =>
        HttpResponse.json(
          makeApiErrorBody({
            code: 'keitaro_error',
            detail: 'Keitaro вернул ошибку.',
            context: { campaign_id: 4321, step: 'create_flow_2', rolled_back: false },
          }),
          { status: 502 },
        ),
      ),
    );
    const { user, submitButton, fill } = setup();
    const writeText = vi.spyOn(navigator.clipboard, 'writeText');
    await fill();

    await user.click(submitButton());

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Keitaro вернул ошибку.');
    expect(alert).toHaveTextContent('ID кампании в Keitaro: 4321');
    expect(alert).toHaveTextContent(/откат не выполнен/);
    expect(alert).toHaveTextContent(`Код: ${TEST_REQUEST_ID.slice(0, 8)}`);
    expect(alert).not.toHaveTextContent(TEST_REQUEST_ID);
    expect(alert).not.toHaveTextContent(/могла быть создана/);

    await user.click(screen.getByRole('button', { name: 'Скопировать код запроса' }));
    expect(writeText).toHaveBeenCalledWith(TEST_REQUEST_ID);
    // Форма не сбрасывается: можно повторить.
    expect(submitButton()).toBeEnabled();
  });

  it('сообщает о выполненном откате и убирает блок при повторной отправке', async () => {
    failWith('POST', '/api/campaigns', 502, 'keitaro_error', {
      context: { campaign_id: 4321, rolled_back: true },
    });
    const { user, submitButton, fill } = setup();
    await fill();
    await user.click(submitButton());
    expect(await screen.findByRole('alert')).toHaveTextContent(/Откат выполнен/);

    let release = () => {};
    mockCreate(new Promise<void>((resolve) => (release = resolve)));
    await user.click(submitButton());

    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    release();
    await waitFor(() => expect(callsTo('POST', '/api/campaigns')).toBe(2));
  });

  it('предупреждает, что кампания могла быть создана (`may_exist`)', async () => {
    failWith('POST', '/api/campaigns', 502, 'keitaro_unavailable', {
      detail: 'Keitaro не ответил.',
      context: { step: 'create_campaign', may_exist: true },
    });
    const { user, submitButton, fill } = setup();
    await fill();

    await user.click(submitButton());

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(/Кампания могла быть создана/);
    expect(alert).not.toHaveTextContent(/ID кампании|[Оо]ткат/);
    expect(screen.getByRole('link', { name: 'список кампаний' })).toHaveAttribute('href', '/');
  });

  it('сообщает о сетевой ошибке', async () => {
    failWith('POST', '/api/campaigns', 0, 'network_error');
    const { user, submitButton, fill } = setup();
    await fill();

    await user.click(submitButton());

    expect(await screen.findByRole('alert')).toHaveTextContent('Нет связи с сервером');
  });
});
