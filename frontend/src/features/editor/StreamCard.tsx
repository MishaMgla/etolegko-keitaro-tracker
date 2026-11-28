import { useIsMutating } from '@tanstack/react-query';
import { type ReactNode, useId, useRef, useState } from 'react';

import { mutationKeys, useStreamAction } from '@/api/hooks';
import { Button } from '@/components/ui/button';
import { showApiError } from '@/features/campaigns/show-api-error';

import type { StreamView } from '@/api/types';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { cn } from '@/lib/utils';

import { AddOfferControl } from './AddOfferControl';
import { OfferRow } from './OfferRow';
import { HistorySheet } from './HistorySheet';
import { OfferActions } from './OfferActions';

export interface StreamCardProps {
  stream: StreamView;
  /** Точка расширения: кнопки действий над потоком, в шапке карточки справа. */
  actionsSlot?: ReactNode;
  /** Точка расширения: баннеры состояния потока, между шапкой и офферами. */
  bannersSlot?: ReactNode;
  /** Точка расширения: низ карточки под офферами (добавление оффера, панель публикации). */
  footerSlot?: ReactNode;
}

function StreamMeta({ stream }: { stream: StreamView }) {
  return (
    <span className="text-muted-foreground">
      Позиция: {stream.position} · Схема: {stream.schema}
    </span>
  );
}

/** Таблица офферов; есть и у потока без единой строки (ED-2). */
function OffersTable({ stream }: { stream: StreamView }) {
  return (
    // Роли заданы явно: на узком экране смена `display` иначе лишает таблицу семантики.
    <Table role="table" aria-label={`Офферы потока «${stream.name}»`} className="max-sm:block">
      <TableHeader role="rowgroup" className="max-sm:sr-only">
        <TableRow role="row">
          <TableHead role="columnheader">ID</TableHead>
          <TableHead role="columnheader">Название</TableHead>
          <TableHead role="columnheader">Страны</TableHead>
          <TableHead role="columnheader">Доля, %</TableHead>
          <TableHead role="columnheader">Статус</TableHead>
          <TableHead role="columnheader">
            <span className="sr-only">Действия</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody role="rowgroup" className="max-sm:block max-sm:space-y-2 max-sm:[&_tr:last-child]:border">
        {stream.offers.map((row) => (
          <OfferRow
            key={row.offer_id}
            row={row}
            streamId={stream.id}
            actionsSlot={<OfferActions row={row} streamId={stream.id} disabled={!!stream.readonly_reason} />}
          />
        ))}
        {stream.offers.length === 0 && (
          <TableRow role="row" className="max-sm:block">
            <TableCell
              role="cell"
              colSpan={6}
              className="text-center text-muted-foreground max-sm:block max-sm:whitespace-normal"
            >
              В потоке нет офферов.
            </TableCell>
          </TableRow>
        )}
      </TableBody>
    </Table>
  );
}

/**
 * Карточка потока в режиме просмотра. Офферный поток — шапка, признак изменений и таблица офферов;
 * остальные — одна строка без редактирования (ED-2).
 *
 * Действия сюда не встроены: их подключают через слоты `actionsSlot`, `bannersSlot`, `footerSlot`.
 * Переданный слот рендерится у потока любого вида; без него в разметке не остаётся пустых обёрток.
 */
export function StreamCard({ stream, actionsSlot, bannersSlot, footerSlot }: StreamCardProps) {
  const titleId = useId();
  const [historyOpen, setHistoryOpen] = useState(false);
  const historyRef = useRef<HTMLButtonElement>(null);
  const action = useStreamAction(stream.id);
  const busy = useIsMutating({ mutationKey: mutationKeys.stream(stream.id) }) > 0;
  const run = (type: 'normalize' | 'cancel') =>
    action.mutate({ type }, { onError: (error) => showApiError(error, 'Не удалось изменить поток.') });
  // Жёлтым бывает только офферный поток: остальные не редактируются.
  const dirty = stream.is_offer_stream && stream.dirty;

  return (
    <Card
      size="sm"
      role="region"
      aria-labelledby={titleId}
      data-stream-id={stream.id}
      className={cn(dirty && 'bg-yellow-50 ring-yellow-500')}
    >
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
            <h2 id={titleId} className="text-base font-medium break-words">
              {stream.name}
            </h2>
            <StreamMeta stream={stream} />
            {!stream.is_offer_stream && <span>Содержимое не редактируется</span>}
            {dirty && (
              <Badge className="border-yellow-600 bg-yellow-200 text-yellow-950">
                Есть изменения: {stream.changes_count}
              </Badge>
            )}
          </div>
          {actionsSlot && <div className="flex flex-wrap gap-2">{actionsSlot}</div>}
        </div>
        {stream.is_offer_stream && (
          <div className="flex flex-wrap gap-2">
            {stream.share_sum_invalid && (
              <Button
                type="button"
                disabled={busy || !!stream.readonly_reason}
                onClick={() => run('normalize')}
              >
                Выровнять доли
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              disabled={!stream.dirty || busy || !!stream.readonly_reason}
              onClick={() => run('cancel')}
            >
              Отменить
            </Button>
            <Button
              ref={historyRef}
              type="button"
              variant="outline"
              disabled={busy}
              onClick={() => setHistoryOpen(true)}
            >
              История
            </Button>
            <HistorySheet
              streamId={stream.id}
              open={historyOpen}
              onOpenChange={setHistoryOpen}
              triggerRef={historyRef}
            />
          </div>
        )}
        {bannersSlot}
        {stream.is_offer_stream && <OffersTable stream={stream} />}
        {stream.is_offer_stream && (
          <AddOfferControl streamId={stream.id} disabled={!!stream.readonly_reason} />
        )}
        {footerSlot}
      </CardContent>
    </Card>
  );
}
