import { screen, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';

import type { OfferRow as OfferRowData } from '@/api/types';
import { Table, TableBody } from '@/components/ui/table';
import { makeStreamView, makeOfferRow, type OfferRowOverrides } from '@/test/factories';
import { renderWithProviders } from '@/test/render';

import { OfferRow } from './OfferRow';
import { StreamCard } from './StreamCard';

const STATUS_LABELS = ['Активен', 'Удалён', 'Отключён в Keitaro', 'Не опубликован'];

function renderRow(overrides: OfferRowOverrides = {}, actionsSlot?: ReactNode) {
  const row: OfferRowData = makeOfferRow(overrides);
  renderWithProviders(
    <Table>
      <TableBody>
        <OfferRow row={row} streamId={11} actionsSlot={actionsSlot} />
      </TableBody>
    </Table>,
  );
  return screen.getByRole('row');
}

/** Тексты значений ячеек без подписей, видимых только на узком экране. */
function cellValues(row: HTMLElement): string[] {
  return [...row.children].map((cell) => {
    const copy = cell.cloneNode(true) as HTMLElement;
    copy.querySelectorAll('[aria-hidden="true"]').forEach((label) => label.remove());
    return copy.textContent ?? '';
  });
}

describe('OfferRow', () => {
  it('показывает ID, название, страны и долю', () => {
    const row = renderRow({ offer_id: 205, name: 'Miaflow', countries: ['RO', 'PL'], share: 40 });

    expect(cellValues(row)).toEqual(['205', 'Miaflow', 'RO, PL', '40', 'Активен', '']);
    expect(row).toHaveAttribute('data-offer-id', '205');
    expect(row).toHaveAttribute('data-stream-id', '11');
  });

  it('ставит прочерк вместо пустых названия и стран', () => {
    const row = renderRow({ name: '', countries: [] });

    expect(cellValues(row).slice(1, 3)).toEqual(['—', '—']);
  });

  it.each<[string, OfferRowOverrides, string]>([
    ['active', { status: 'active', base_status: 'active' }, 'Активен'],
    ['removed', { status: 'removed', base_status: 'active', share: 0 }, 'Удалён'],
    ['disabled', { status: 'disabled', base_status: 'disabled' }, 'Отключён в Keitaro'],
    ['base_status="none"', { status: 'active', base_status: 'none' }, 'Не опубликован'],
  ])('состояние %s — свой бейдж', (_, overrides, expected) => {
    renderRow(overrides);

    expect(screen.getByText(expected)).toHaveAttribute('data-slot', 'badge');
    for (const other of STATUS_LABELS.filter((label) => label !== expected)) {
      expect(screen.queryByText(other)).not.toBeInTheDocument();
    }
  });

  it('удалённую строку оформляет серым', () => {
    expect(renderRow({ status: 'removed', share: 0 })).toHaveClass('text-neutral-600', 'bg-neutral-100');
  });

  it('обычную строку серым не оформляет', () => {
    expect(renderRow()).not.toHaveClass('text-neutral-600');
  });

  it('изменённую долю показывает как «старая → новая»', () => {
    renderRow({ base_share: 33, share: 25, changed: { share: true } });

    expect(screen.getByText('33 → 25')).toBeInTheDocument();
  });

  it('без changed.share показывает только текущую долю', () => {
    const row = renderRow({ base_share: 33, share: 25, changed: { share: false } });

    expect(cellValues(row)[3]).toBe('25');
    expect(row).not.toHaveTextContent('→');
  });

  it('закреплённую строку отмечает значком с доступным именем', () => {
    renderRow({ pinned: true });

    expect(screen.getByRole('img', { name: 'Закреплён' })).toBeInTheDocument();
  });

  it('без pin значка нет', () => {
    // Был закреплён в Keitaro, в черновике откреплён.
    renderRow({ pinned: false, base_pinned: true, changed: { pin: true } });

    expect(screen.queryByRole('img')).not.toBeInTheDocument();
  });

  it('рендерит слот действий в последней ячейке', () => {
    const row = renderRow({}, <button type="button">Действие</button>);

    expect(row.lastElementChild).toContainElement(screen.getByRole('button', { name: 'Действие' }));
  });

  it('без слота последняя ячейка пуста', () => {
    expect(renderRow().lastElementChild).toBeEmptyDOMElement();
  });
});

it('выделяет только оффер с ошибкой последней публикации', () => {
  renderWithProviders(
    <StreamCard
      stream={makeStreamView({ last_push_error: { code: 'invalid_offer', detail: 'Ошибка', offer_id: 102 } })}
    />,
  );
  const rows = screen.getAllByRole('row');
  const failed = rows.find((row) => row.dataset.offerId === '102')!;
  const other = rows.find((row) => row.dataset.offerId === '101')!;
  expect(failed).toHaveClass('bg-red-50');
  expect(within(failed).getByText('Ошибка публикации')).toBeInTheDocument();
  expect(other).not.toHaveClass('bg-red-50');
  expect(within(other).queryByText('Ошибка публикации')).not.toBeInTheDocument();
});
