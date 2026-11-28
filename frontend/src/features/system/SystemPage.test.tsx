import { act, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { ErrorsPage, LastKeitaroCall, SystemStatus } from '@/api/types';
import { formatDateTime } from '@/lib/format';
import {
  makeErrorEvent,
  makeErrorsPage,
  makeSystemStatus,
  TEST_REQUEST_ID,
  TEST_TIME,
} from '@/test/factories';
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

const OTHER_REQUEST_ID = '7c9e6679-7425-40de-944b-e07fc1f90ae7';

/** Отвечает журналом и запоминает параметры каждого запроса. */
function respondWithErrors(respond: (params: URLSearchParams) => ErrorsPage = () => makeErrorsPage()) {
  const queries: Record<string, string>[] = [];
  server.use(
    http.get('/api/system/errors', ({ request }) => {
      const params = new URL(request.url).searchParams;
      queries.push(Object.fromEntries(params));
      return HttpResponse.json(respond(params));
    }),
  );
  return queries;
}

/** Две записи с разными кодами запроса. */
function twoErrors(): ErrorsPage {
  return makeErrorsPage({
    items: [
      makeErrorEvent({ id: 2, message: 'Первая' }),
      makeErrorEvent({ id: 1, message: 'Вторая', source: 'frontend', request_id: OTHER_REQUEST_ID }),
    ],
  });
}

const row = (message: string) => screen.getByText(message).closest('tr')!;
const searchField = () => screen.getByRole('searchbox', { name: 'Код запроса' });
const loadMore = () => screen.queryByRole('button', { name: 'Загрузить ещё' });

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

describe('SystemPage: журнал ошибок', () => {
  it('показывает время, источник, уровень, сообщение и код запроса', async () => {
    const queries = respondWithErrors(() =>
      makeErrorsPage({
        items: [
          makeErrorEvent({ id: 2, message: 'Упал бэкенд', count: 3 }),
          makeErrorEvent({
            id: 1,
            source: 'frontend',
            level: 'warning',
            message: 'Упал фронт',
            request_id: null,
          }),
        ],
      }),
    );
    renderWithProviders(<SystemPage />);
    await screen.findByText('Упал бэкенд');

    const backend = row('Упал бэкенд');
    expect(backend).toHaveTextContent(formatDateTime(TEST_TIME));
    expect(backend).toHaveTextContent('Бэкенд');
    expect(backend).toHaveTextContent('error');
    expect(backend).toHaveTextContent('Повторов: 3');
    expect(backend).toHaveTextContent(TEST_REQUEST_ID.slice(0, 8));
    expect(backend).not.toHaveTextContent(TEST_REQUEST_ID);
    expect(within(backend).getByRole('button', { name: 'Скопировать код запроса' })).toBeInTheDocument();
    const frontend = row('Упал фронт');
    expect(frontend).toHaveTextContent('Фронт');
    expect(frontend).toHaveTextContent('warning');
    expect(frontend).toHaveTextContent('—');
    expect(queries).toEqual([{ limit: '50' }]);
    expect(loadMore()).not.toBeInTheDocument();
  });

  it('фильтр по источнику меняет запрос', async () => {
    const queries = respondWithErrors();
    const { user } = renderWithProviders(<SystemPage />);
    await screen.findByText('Тестовая ошибка');
    const filter = screen.getByRole('group', { name: 'Источник' });
    const option = (name: string) => within(filter).getByRole('button', { name });
    expect(option('Все')).toHaveAttribute('aria-pressed', 'true');

    await user.click(option('Фронт'));
    await vi.waitFor(() => expect(queries.at(-1)).toEqual({ source: 'frontend', limit: '50' }));
    expect(option('Фронт')).toHaveAttribute('aria-pressed', 'true');
    expect(option('Все')).toHaveAttribute('aria-pressed', 'false');

    await user.click(option('Бэкенд'));
    await vi.waitFor(() => expect(queries.at(-1)).toEqual({ source: 'backend', limit: '50' }));
    expect(queries).toHaveLength(3);
  });

  it('по полному request_id ищет на сервере', async () => {
    const queries = respondWithErrors((params) =>
      params.has('request_id')
        ? makeErrorsPage({ items: [makeErrorEvent({ message: 'Найденная' })] })
        : makeErrorsPage(),
    );
    const { user } = renderWithProviders(<SystemPage />);
    await screen.findByText('Тестовая ошибка');

    await user.click(searchField());
    // Пробелы и регистр при вставке не мешают.
    await user.paste(`  ${TEST_REQUEST_ID.toUpperCase()} `);

    expect(await screen.findByText('Найденная')).toBeInTheDocument();
    expect(queries).toEqual([{ limit: '50' }, { request_id: TEST_REQUEST_ID, limit: '50' }]);
  });

  it('набор кода по буквам отправляет только запрос с полным кодом', async () => {
    const queries = respondWithErrors();
    const { user } = renderWithProviders(<SystemPage />);
    await screen.findByText('Тестовая ошибка');

    await user.type(searchField(), TEST_REQUEST_ID);

    await vi.waitFor(() => expect(queries).toHaveLength(2));
    expect(queries.at(-1)).toEqual({ request_id: TEST_REQUEST_ID, limit: '50' });
  });

  it('сообщает, что по коду ничего не найдено', async () => {
    respondWithErrors((params) => makeErrorsPage(params.has('request_id') ? { items: [] } : {}));
    const { user } = renderWithProviders(<SystemPage />);
    await screen.findByText('Тестовая ошибка');

    await user.click(searchField());
    await user.paste(OTHER_REQUEST_ID);

    expect(await screen.findByText('Ошибок с этим кодом нет.')).toBeInTheDocument();
  });

  it('по первым 8 символам подсвечивает загруженные записи без запроса к серверу', async () => {
    const queries = respondWithErrors(twoErrors);
    const { user } = renderWithProviders(<SystemPage />);
    await screen.findByText('Первая');

    await user.type(searchField(), OTHER_REQUEST_ID.slice(0, 8));

    expect(row('Вторая')).toHaveAttribute('data-highlighted', 'true');
    expect(row('Вторая').querySelector('mark')).toHaveTextContent(OTHER_REQUEST_ID.slice(0, 8));
    expect(row('Первая')).not.toHaveAttribute('data-highlighted');
    expect(row('Первая').querySelector('mark')).toBeNull();
    expect(screen.getByText('Подсвечено в загруженных записях: 1.')).toBeInTheDocument();
    expect(queries).toHaveLength(1);

    await user.clear(searchField());
    expect(row('Вторая')).not.toHaveAttribute('data-highlighted');
  });

  it('подсказывает загрузить ещё, если начала кода нет среди загруженных', async () => {
    respondWithErrors(() => makeErrorsPage({ next_cursor: 5 }));
    const { user } = renderWithProviders(<SystemPage />);
    await screen.findByText('Тестовая ошибка');

    await user.type(searchField(), 'ffffffff');

    expect(
      screen.getByText('Подсвечено в загруженных записях: 0. Загрузите ещё записи или вставьте полный код.'),
    ).toBeInTheDocument();
  });

  it('раскрывает и скрывает стек и контекст', async () => {
    respondWithErrors(() =>
      makeErrorsPage({
        items: [
          makeErrorEvent({
            stack: 'Traceback: boom at line 7',
            context: { campaign_id: 42 },
            user_agent: 'TestBrowser/1.0',
          }),
        ],
      }),
    );
    const { user } = renderWithProviders(<SystemPage />);
    await screen.findByText('Тестовая ошибка');
    expect(screen.queryByText(/boom at line 7/)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Показать подробности' }));

    expect(screen.getByText(/boom at line 7/)).toBeInTheDocument();
    expect(screen.getByText(/"campaign_id": 42/)).toBeInTheDocument();
    expect(screen.getByText(TEST_REQUEST_ID)).toBeInTheDocument();
    expect(screen.getByText('/api/campaigns')).toBeInTheDocument();
    expect(screen.getByText('TestBrowser/1.0')).toBeInTheDocument();

    const hide = screen.getByRole('button', { name: 'Скрыть подробности' });
    expect(hide).toHaveAttribute('aria-expanded', 'true');
    await user.click(hide);

    expect(screen.queryByText(/boom at line 7/)).not.toBeInTheDocument();
  });

  it('«Загрузить ещё» запрашивает следующую страницу по курсору', async () => {
    const queries = respondWithErrors((params) =>
      params.get('cursor') === '5'
        ? makeErrorsPage({ items: [makeErrorEvent({ id: 4, message: 'Старая' })] })
        : makeErrorsPage({ items: [makeErrorEvent({ id: 5, message: 'Новая' })], next_cursor: 5 }),
    );
    const { user } = renderWithProviders(<SystemPage />);
    await screen.findByText('Новая');

    await user.click(loadMore()!);

    expect(await screen.findByText('Старая')).toBeInTheDocument();
    expect(screen.getByText('Новая')).toBeInTheDocument();
    expect(queries).toEqual([{ limit: '50' }, { cursor: '5', limit: '50' }]);
    expect(loadMore()).not.toBeInTheDocument();
  });

  it('после сбоя следующей страницы сохраняет загруженное и повторяет по тому же курсору', async () => {
    respondWithErrors(() => makeErrorsPage({ next_cursor: 5 }));
    const { user } = renderWithProviders(<SystemPage />);
    await screen.findByText('Тестовая ошибка');
    failWith('GET', '/api/system/errors', 500, 'internal_error');

    await user.click(loadMore()!);

    expect(await screen.findByText('Не удалось загрузить следующие записи')).toBeInTheDocument();
    expect(screen.getByText('Тестовая ошибка')).toBeInTheDocument();
    const queries = respondWithErrors(() =>
      makeErrorsPage({ items: [makeErrorEvent({ id: 4, message: 'Старая' })] }),
    );
    await user.click(screen.getByRole('button', { name: 'Повторить' }));

    expect(await screen.findByText('Старая')).toBeInTheDocument();
    expect(queries).toEqual([{ cursor: '5', limit: '50' }]);
    expect(screen.queryByText('Не удалось загрузить следующие записи')).not.toBeInTheDocument();
  });

  it('«Обновить» перечитывает журнал', async () => {
    respondWithErrors(() => makeErrorsPage({ items: [] }));
    const { user } = renderWithProviders(<SystemPage />);
    expect(await screen.findByText('Ошибок нет.')).toBeInTheDocument();
    respondWithErrors();

    await user.click(screen.getByRole('button', { name: 'Обновить' }));

    expect(await screen.findByText('Тестовая ошибка')).toBeInTheDocument();
  });

  it('при ошибке загрузки показывает код запроса и позволяет повторить', async () => {
    failWith('GET', '/api/system/errors', 500, 'internal_error', {
      request_id: 'abcdef12-0000-4000-8000-000000000000',
    });
    const { user } = renderWithProviders(<SystemPage />);

    const title = await screen.findByText('Не удалось загрузить журнал ошибок');
    const alert = title.closest<HTMLElement>('[role="alert"]')!;
    expect(alert).toHaveTextContent('Код: abcdef12');

    server.resetHandlers();
    await user.click(within(alert).getByRole('button', { name: 'Повторить' }));

    expect(await screen.findByText('Тестовая ошибка')).toBeInTheDocument();
  });
});
