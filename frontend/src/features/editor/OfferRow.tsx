import { PinIcon } from 'lucide-react';
import type { ReactNode } from 'react';

import type { OfferRow as OfferRowData } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { TableCell, TableRow } from '@/components/ui/table';
import { formatShareChange } from '@/lib/format';
import { cn } from '@/lib/utils';

export interface OfferRowProps {
  row: OfferRowData;
  /** Поток строки: действиям над оффером нужен его `id`. */
  streamId: number;
  pushError?: boolean;
  /** Точка расширения: кнопки действий над оффером, в последней ячейке строки. */
  actionsSlot?: ReactNode;
}

interface StatusLook {
  label: string;
  badgeClass?: string;
}

/** Статус строки словами: он не должен читаться только по цвету (UX-2). */
function statusLook({ status, base_status }: OfferRowData): StatusLook {
  if (status === 'removed') {
    return { label: 'Удалён', badgeClass: 'bg-neutral-200 text-neutral-700' };
  }
  if (status === 'disabled') {
    return { label: 'Отключён в Keitaro', badgeClass: 'border-neutral-400' };
  }
  if (base_status === 'none') {
    return { label: 'Не опубликован', badgeClass: 'border-yellow-600 bg-yellow-100 text-yellow-950' };
  }
  return { label: 'Активен' };
}

/**
 * Строка оффера в режиме просмотра: ID, название, страны, доля («33 → 25», если изменена), pin и статус.
 * Рендерит `<tr>`, поэтому живёт внутри таблицы. Уже 640 px строка выглядит карточкой с подписями значений.
 *
 * Действия сюда не встроены: их подключают через `actionsSlot`.
 */
export function OfferRow({ row, streamId, actionsSlot, pushError }: OfferRowProps) {
  const { label, badgeClass } = statusLook(row);

  return (
    <TableRow
      role="row"
      data-stream-id={streamId}
      data-offer-id={row.offer_id}
      data-status={row.status}
      className={cn(
        'max-sm:block max-sm:rounded-lg max-sm:border max-sm:py-1',
        row.status === 'removed' && 'bg-neutral-100 text-neutral-600',
        pushError && 'bg-red-50',
      )}
    >
      <Cell label="ID">{row.offer_id}</Cell>
      {/* Название переносится, а не растягивает таблицу. */}
      <TableCell
        role="cell"
        className="min-w-40 break-words whitespace-normal max-sm:block max-sm:font-medium"
      >
        {row.name || '—'}
        {pushError && <span className="ml-2 text-red-700">Ошибка публикации</span>}
      </TableCell>
      <Cell label="Страны">{row.countries.join(', ') || '—'}</Cell>
      <Cell label="Доля, %">
        <span className="inline-flex items-center gap-2">
          <span>{row.changed.share ? formatShareChange(row.base_share, row.share) : row.share}</span>
          {row.pinned && (
            <span
              role="img"
              aria-label="Закреплён"
              title="Закреплён"
              className="inline-flex items-center gap-1"
            >
              <PinIcon aria-hidden className="size-3.5" />
              <span className="sm:hidden">Закреплён</span>
            </span>
          )}
        </span>
      </Cell>
      <Cell label="Статус">
        <Badge variant="outline" className={badgeClass}>
          {label}
        </Badge>
      </Cell>
      {/* Ячейка есть всегда, чтобы колонки совпадали с заголовком; пустая на узком экране скрыта. */}
      <TableCell role="cell" className="text-right max-sm:flex max-sm:justify-end max-sm:empty:hidden">
        {actionsSlot}
      </TableCell>
    </TableRow>
  );
}

/** Ячейка с подписью значения для узкого экрана, где заголовки таблицы скрыты. */
function Cell({ label, children }: { label: string; children: ReactNode }) {
  return (
    <TableCell
      role="cell"
      className="whitespace-normal max-sm:flex max-sm:items-center max-sm:justify-between max-sm:gap-3 max-sm:py-1"
    >
      {/* Экранному диктору колонку называет заголовок таблицы. */}
      <span aria-hidden className="text-muted-foreground sm:hidden">
        {label}
      </span>
      <span className="min-w-0">{children}</span>
    </TableCell>
  );
}
