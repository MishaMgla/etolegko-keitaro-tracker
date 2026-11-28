import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { lastRequestId, request } from '@/api/client';
import { report } from '@/lib/logger';

import { ErrorBoundary } from './ErrorBoundary';

vi.mock('@/lib/logger', () => ({ report: vi.fn() }));

function Broken({ thrown = new Error('Рендер упал') }: { thrown?: unknown }): never {
  throw thrown;
}

function renderBroken(thrown?: unknown) {
  return render(
    <ErrorBoundary>
      <Broken thrown={thrown} />
    </ErrorBoundary>,
  );
}

beforeEach(() => {
  vi.mocked(report).mockClear();
  // React сам пишет перехваченные ошибки в консоль.
  vi.spyOn(console, 'error').mockImplementation(() => {});
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('ErrorBoundary', () => {
  it('без ошибки показывает детей и молчит', () => {
    render(
      <ErrorBoundary>
        <p>Всё хорошо</p>
      </ErrorBoundary>,
    );

    expect(screen.getByText('Всё хорошо')).toBeInTheDocument();
    expect(screen.queryByText('Что-то пошло не так')).not.toBeInTheDocument();
    expect(report).not.toHaveBeenCalled();
  });

  it('показывает экран ошибки и сообщает о ней в логгер со стеком', () => {
    renderBroken();

    expect(screen.getByRole('heading', { name: 'Что-то пошло не так' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Перезагрузить' })).toBeInTheDocument();
    expect(report).toHaveBeenCalledTimes(1);
    expect(report).toHaveBeenCalledWith({
      level: 'error',
      message: 'Рендер упал',
      stack: expect.stringContaining('Рендер упал'),
      request_id: null,
      context: { source: 'ErrorBoundary', componentStack: expect.stringContaining('Broken') },
    });
  });

  // Идёт до тестов с запросами: код последнего запроса живёт в модуле клиента до конца файла.
  it('пока запросов не было, кода запроса на экране нет', () => {
    renderBroken();

    expect(screen.queryByText(/Код последнего запроса/)).not.toBeInTheDocument();
  });

  it('показывает короткий код последнего запроса и копирует полный', async () => {
    const user = userEvent.setup();
    await request('GET', '/api/system/status');
    const requestId = lastRequestId()!;

    renderBroken();
    // Запрос после падения не должен подменить код на экране.
    await request('GET', '/api/system/status');
    await user.click(screen.getByRole('button', { name: 'Скопировать код запроса' }));

    expect(screen.getByText(requestId.slice(0, 8))).toBeInTheDocument();
    await expect(navigator.clipboard.readText()).resolves.toBe(requestId);
    expect(report).toHaveBeenCalledWith(expect.objectContaining({ request_id: requestId }));
  });

  it('переживает брошенное значение, не являющееся Error', () => {
    renderBroken('просто строка');

    expect(screen.getByText('Что-то пошло не так')).toBeInTheDocument();
    expect(report).toHaveBeenCalledWith(
      expect.objectContaining({ message: 'просто строка', stack: expect.any(String) }),
    );
  });

  it('«Перезагрузить» перезагружает страницу', async () => {
    const user = userEvent.setup();
    const reload = vi.fn();
    renderBroken();
    // `location.reload` в jsdom не переопределить, поэтому подменяется весь `location`.
    vi.stubGlobal('location', { reload });

    await user.click(screen.getByRole('button', { name: 'Перезагрузить' }));

    expect(reload).toHaveBeenCalledTimes(1);
  });
});
