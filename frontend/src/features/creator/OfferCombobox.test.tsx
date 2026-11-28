import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { delay, http, HttpResponse } from 'msw';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { formatDateTime } from '@/lib/format';
import {
  makeOfferItem,
  makeOfferSearchResponse,
  makeOffersRefreshResponse,
  makeOffersStatus,
  TEST_REQUEST_ID,
  TEST_TIME,
} from '@/test/factories';
import { callsTo, failWith, server } from '@/test/msw';
import { renderWithProviders } from '@/test/render';

import { OfferCombobox, type OfferComboboxProps } from './OfferCombobox';

const NEW_TIME = '2026-11-27T15:30:45.000000Z';

const OFFERS = [
  makeOfferItem({ id: 18002, name: 'Казино Альфа', countries: ['AU', 'NZ'] }),
  makeOfferItem({ id: 18003, name: 'Казино Бета', countries: [] }),
];

/** Подменяет поиск и запоминает параметры каждого запроса. */
function mockSearch(items = OFFERS) {
  const requests: Record<string, string>[] = [];
  server.use(
    http.get('/api/offers', ({ request }) => {
      requests.push(Object.fromEntries(new URL(request.url).searchParams));
      return HttpResponse.json(makeOfferSearchResponse({ items }));
    }),
  );
  return requests;
}

type HarnessProps = Partial<Omit<OfferComboboxProps, 'value'>> & { initial?: number | null };

/** Как в форме: значение живёт снаружи компонента. */
function Harness({ initial = null, onChange, ...props }: HarnessProps) {
  const [value, setValue] = useState(initial);
  return (
    <OfferCombobox
      {...props}
      value={value}
      onChange={(offer) => {
        setValue(offer?.id ?? null);
        onChange?.(offer);
      }}
    />
  );
}

function setup(props: HarnessProps = {}) {
  const onChange = vi.fn();
  const view = renderWithProviders(
    <>
      <label htmlFor="offer">Оффер</label>
      <Harness id="offer" onChange={onChange} {...props} />
    </>,
  );
  const trigger = screen.getByRole('button', { name: 'Оффер' });
  const open = async () => {
    await view.user.click(trigger);
    return screen.getByRole('combobox', { name: 'Поиск оффера' });
  };
  return { ...view, onChange, trigger, open };
}

const popup = () => screen.getByRole('dialog', { name: 'Выбор оффера' });
const status = () => within(popup()).getByRole('status');
const refreshButton = () => screen.getByRole('button', { name: 'Обновить каталог' });
const findOption = (name: RegExp) => screen.findByRole('option', { name });

afterEach(() => {
  vi.useRealTimers();
});

describe('OfferCombobox: поиск', () => {
  it('не ищет, пока ничего не введено', async () => {
    const { user, open } = setup();
    const input = await open();

    await user.type(input, '   ');

    expect(status()).toHaveTextContent('Введите название или ID оффера');
    await screen.findByText(/Синхронизирован/);
    expect(callsTo('GET', '/api/offers')).toBe(0);
  });

  it('на ввод «18002» делает один запрос и показывает «ID · название · страны»', async () => {
    const requests = mockSearch();
    const { user, open } = setup();

    await user.type(await open(), '18002');

    expect(status()).toHaveTextContent('Поиск…');
    expect(await findOption(/18002 · Казино Альфа · AU, NZ/)).toBeInTheDocument();
    expect(screen.getByRole('option', { name: '18003 · Казино Бета · —' })).toBeInTheDocument();
    expect(status()).toHaveTextContent('Найдено: 2');
    expect(requests).toEqual([{ q: '18002' }]);
  });

  it('ждёт паузу 250 мс: три быстрых символа — один запрос', async () => {
    const requests = mockSearch();
    const { open } = setup();
    const input = await open();
    await screen.findByText(/Синхронизирован/);
    // `fetch` вызывается сразу, а обработчик MSW — позже, поэтому момент запроса ловим здесь.
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    const type = (text: string) => fireEvent.change(input, { target: { value: text } });
    const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

    type('1');
    await wait(200);
    type('18');
    await wait(200);
    type('180');
    await wait(249);
    expect(fetchSpy).not.toHaveBeenCalled();

    await wait(1);
    expect(fetchSpy).toHaveBeenCalledTimes(1);

    // MSW и react-query тоже пользуются таймерами: даём ответу дойти, пока они подменены.
    await wait(100);
    vi.useRealTimers();
    expect(await findOption(/Казино Альфа/)).toBeInTheDocument();
    expect(requests).toEqual([{ q: '180' }]);
  });

  it('во время паузы прячет прежние результаты, и Enter их не выбирает', async () => {
    mockSearch();
    const { user, open, onChange } = setup();
    const input = await open();
    await user.type(input, 'каз');
    await findOption(/Казино Альфа/);

    await user.type(input, 'и{Enter}');

    expect(screen.queryByRole('option')).not.toBeInTheDocument();
    expect(status()).toHaveTextContent('Поиск…');
    expect(onChange).not.toHaveBeenCalled();
  });

  it('передаёт excludeStreamId в запрос', async () => {
    const requests = mockSearch();
    const { user, open } = setup({ excludeStreamId: 5000 });

    await user.type(await open(), 'каз');

    await findOption(/Казино Альфа/);
    expect(requests).toEqual([{ q: 'каз', exclude_stream_id: '5000' }]);
  });

  it('на пустой ответ пишет «Ничего не найдено»', async () => {
    mockSearch([]);
    const { user, open } = setup();

    await user.type(await open(), 'нет такого');

    await waitFor(() => expect(status()).toHaveTextContent('Ничего не найдено'));
    expect(screen.queryByRole('option')).not.toBeInTheDocument();
  });

  it('показывает ошибку поиска с кодом запроса и повторяет по кнопке', async () => {
    failWith('GET', '/api/offers', 502, 'keitaro_error', {
      detail: 'Keitaro недоступен',
      request_id: TEST_REQUEST_ID,
    });
    const { user, open } = setup();
    const input = await open();

    await user.type(input, 'каз');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Не удалось выполнить поиск. Keitaro недоступен');
    expect(alert).toHaveTextContent('Код: 0f8fad5b');
    expect(screen.queryByText('Ничего не найдено')).not.toBeInTheDocument();

    mockSearch();
    within(alert).getByRole('button', { name: 'Повторить' }).focus();
    await user.keyboard('{Enter}');

    expect(await findOption(/Казино Альфа/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(input).toHaveFocus();
  });
});

describe('OfferCombobox: выбор', () => {
  it('отдаёт объект оффера, закрывает список и показывает выбранное', async () => {
    mockSearch();
    const { user, open, onChange, trigger } = setup();
    await user.type(await open(), 'каз');

    await user.click(await findOption(/Казино Альфа/));

    expect(onChange).toHaveBeenCalledExactlyOnceWith({
      id: 18002,
      name: 'Казино Альфа',
      countries: ['AU', 'NZ'],
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(trigger).toHaveTextContent('18002 · Казино Альфа · AU, NZ');
    expect(trigger).toHaveAccessibleDescription('18002 · Казино Альфа · AU, NZ');
    expect(trigger).toHaveFocus();
  });

  it('при повторном открытии начинает с пустого поиска', async () => {
    mockSearch();
    const { user, open } = setup();
    await user.type(await open(), 'каз');
    await user.click(await findOption(/Казино Альфа/));

    const input = await open();

    expect(input).toHaveValue('');
    expect(screen.queryByRole('option')).not.toBeInTheDocument();
  });

  it('отмечает выбранный оффер в списке', async () => {
    mockSearch();
    const { user, open } = setup({ initial: 18003 });

    await user.type(await open(), 'каз');

    expect(await findOption(/Казино Бета · —, выбран/)).toHaveAttribute('data-checked', 'true');
    expect(screen.getByRole('option', { name: /Казино Альфа/ })).toHaveAttribute('data-checked', 'false');
  });

  it('для значения, выбранного не здесь, показывает его ID', () => {
    const { trigger } = setup({ initial: 7 });

    expect(trigger).toHaveTextContent('Оффер с ID 7');
  });

  it('очищает выбор отдельной кнопкой', async () => {
    const { user, onChange, trigger } = setup({ initial: 7 });

    await user.click(screen.getByRole('button', { name: 'Очистить выбор оффера' }));

    expect(onChange).toHaveBeenCalledExactlyOnceWith(null);
    expect(trigger).toHaveTextContent('Выберите оффер');
    expect(trigger).toHaveFocus();
    expect(screen.queryByRole('button', { name: 'Очистить выбор оффера' })).not.toBeInTheDocument();
  });

  it('работает с клавиатуры: открыть, выбрать стрелками, закрыть по Escape', async () => {
    mockSearch();
    const { user, onChange, trigger } = setup();

    await user.tab();
    expect(trigger).toHaveFocus();
    await user.keyboard('{Enter}');
    expect(screen.getByRole('combobox', { name: 'Поиск оффера' })).toHaveFocus();
    await user.keyboard('каз');
    await findOption(/Казино Альфа/);
    expect(screen.getByRole('listbox', { name: 'Офферы' })).toBeInTheDocument();
    await user.keyboard('{ArrowDown}{Enter}');

    expect(onChange).toHaveBeenLastCalledWith(OFFERS[1]);
    expect(trigger).toHaveFocus();

    await user.keyboard('{Enter}');
    expect(popup()).toBeInTheDocument();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it('помечает кнопку при invalid', () => {
    const { trigger } = setup({ invalid: true });

    expect(trigger).toHaveAttribute('aria-invalid', 'true');
  });

  it('без invalid не помечает', () => {
    const { trigger } = setup();

    expect(trigger).not.toHaveAttribute('aria-invalid');
  });
});

describe('OfferCombobox: каталог', () => {
  it('показывает время синхронизации и число офферов', async () => {
    const { open } = setup();

    await open();

    expect(
      await screen.findByText(`Синхронизирован: ${formatDateTime(TEST_TIME)} · офферов: 3`),
    ).toBeInTheDocument();
  });

  it('сообщает о несинхронизированном каталоге и прошлой ошибке', async () => {
    server.use(
      http.get('/api/offers/status', () =>
        HttpResponse.json(makeOffersStatus({ count: 0, synced_at: null, last_error: 'таймаут' })),
      ),
    );
    const { open } = setup();

    await open();

    expect(await screen.findByText('Каталог ещё не синхронизирован')).toBeInTheDocument();
    expect(screen.getByText('Ошибка последнего обновления: таймаут')).toBeInTheDocument();
  });

  it('берёт время из поиска, если он синхронизировал каталог позже', async () => {
    server.use(
      http.get('/api/offers', () => HttpResponse.json(makeOfferSearchResponse({ synced_at: NEW_TIME }))),
    );
    const { user, open } = setup();

    await user.type(await open(), 'оф');

    expect(await screen.findByText(new RegExp(formatDateTime(NEW_TIME)))).toBeInTheDocument();
  });

  it('«Обновить каталог» вызывает refresh, показывает новое время и новые результаты', async () => {
    let refreshed = false;
    server.use(
      http.post('/api/offers/refresh', () => {
        refreshed = true;
        return HttpResponse.json(makeOffersRefreshResponse({ synced_at: NEW_TIME }));
      }),
      http.get('/api/offers/status', () =>
        HttpResponse.json(makeOffersStatus(refreshed ? { count: 4, synced_at: NEW_TIME } : {})),
      ),
      http.get('/api/offers', () =>
        HttpResponse.json(
          refreshed
            ? makeOfferSearchResponse({ items: OFFERS, synced_at: NEW_TIME })
            : makeOfferSearchResponse({ items: [] }),
        ),
      ),
    );
    const { user, open } = setup();
    await user.type(await open(), 'каз');
    await waitFor(() => expect(status()).toHaveTextContent('Ничего не найдено'));

    await user.click(refreshButton());

    expect(
      await screen.findByText(`Синхронизирован: ${formatDateTime(NEW_TIME)} · офферов: 4`),
    ).toBeInTheDocument();
    expect(await findOption(/Казино Альфа/)).toBeInTheDocument();
    expect(callsTo('POST', '/api/offers/refresh')).toBe(1);
  });

  it('во время обновления крутит спиннер и не шлёт повторный запрос', async () => {
    let release = () => {};
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.use(
      http.post('/api/offers/refresh', async () => {
        await gate;
        await delay(0);
        return HttpResponse.json(makeOffersRefreshResponse());
      }),
    );
    const { user, open } = setup();
    await open();

    await user.click(refreshButton());

    await waitFor(() => expect(refreshButton()).toHaveAttribute('aria-busy', 'true'));
    expect(refreshButton()).toHaveAttribute('aria-disabled', 'true');
    expect(refreshButton().querySelector('.animate-spin')).not.toBeNull();
    await user.click(refreshButton());
    expect(refreshButton()).toHaveFocus();

    release();

    await waitFor(() => expect(refreshButton()).toHaveAttribute('aria-busy', 'false'));
    expect(refreshButton().querySelector('.animate-spin')).toBeNull();
    expect(callsTo('POST', '/api/offers/refresh')).toBe(1);
  });

  it('кнопка обновления доступна с клавиатуры', async () => {
    mockSearch();
    const { user, open, onChange } = setup();
    await user.type(await open(), 'каз');
    await findOption(/Казино Альфа/);

    await user.tab();
    expect(refreshButton()).toHaveFocus();
    await user.keyboard('{Enter}');

    await waitFor(() => expect(callsTo('POST', '/api/offers/refresh')).toBe(1));
    // Enter на кнопке не выбирает подсвеченный в списке оффер.
    expect(onChange).not.toHaveBeenCalled();
    expect(popup()).toBeInTheDocument();
  });

  it('на ошибку обновления показывает toast с кодом запроса', async () => {
    failWith('POST', '/api/offers/refresh', 502, 'keitaro_error', {
      detail: 'Keitaro не отвечает',
      request_id: TEST_REQUEST_ID,
    });
    const { user, open } = setup();
    await open();

    await user.click(refreshButton());

    expect(await screen.findByText('Keitaro не отвечает')).toBeInTheDocument();
    expect(screen.getByText('Код: 0f8fad5b')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Скопировать код запроса' }));
    await expect(navigator.clipboard.readText()).resolves.toBe(TEST_REQUEST_ID);
  });

  it('сообщает об ошибке, даже если компонент уже убран', async () => {
    failWith('POST', '/api/offers/refresh', 502, 'keitaro_error', { detail: 'Keitaro не отвечает' });
    function Removable() {
      const [shown, setShown] = useState(true);
      return (
        <>
          <button type="button" onClick={() => setShown(false)}>
            Убрать поле
          </button>
          {shown && <OfferCombobox value={null} onChange={() => {}} />}
        </>
      );
    }
    const { user } = renderWithProviders(<Removable />);
    await user.click(screen.getByRole('button', { name: 'Выберите оффер' }));

    fireEvent.click(refreshButton());
    fireEvent.click(screen.getByRole('button', { name: 'Убрать поле' }));

    expect(await screen.findByText('Keitaro не отвечает')).toBeInTheDocument();
  });
});
