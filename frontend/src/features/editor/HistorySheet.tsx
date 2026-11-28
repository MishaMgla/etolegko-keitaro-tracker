import type { RefObject } from 'react';

import { useStreamEvents } from '@/api/hooks';
import { Button } from '@/components/ui/button';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet';
import { formatDateTime } from '@/lib/format';
import type { StreamEventItem } from '@/api/types';

const labels: Record<StreamEventItem['kind'], string> = {
  add: 'Добавлен',
  remove: 'Удалён',
  restore: 'Возвращён',
  pin: 'Закреплён',
  unpin: 'Откреплён',
  normalize: 'Доли выровнены',
  cancel: 'Изменения отменены',
  push: 'Опубликовано',
  external_change: 'Внешнее изменение',
};

function Events({ streamId }: { streamId: number }) {
  const query = useStreamEvents(streamId);
  const events = query.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <div
      className="overflow-y-auto px-4 pb-4"
      onScroll={(e) => {
        const el = e.currentTarget;
        if (
          el.scrollTop + el.clientHeight >= el.scrollHeight - 50 &&
          query.hasNextPage &&
          !query.isFetchingNextPage
        )
          void query.fetchNextPage();
      }}
    >
      {query.isPending && <p>Загрузка истории…</p>}
      {query.isError && <p role="alert">Не удалось загрузить историю.</p>}
      {(['draft', 'published'] as const).map((scope) => (
        <section key={scope}>
          <h3 className="font-medium">{scope === 'draft' ? 'Черновик' : 'Опубликовано'}</h3>
          {events
            .filter((event) => event.scope === scope)
            .map((event) => (
              <div key={event.id} className="border-b py-2">
                <p>
                  {labels[event.kind]}
                  {event.offer_id !== null && ` · Оффер ${event.offer_id}`} ·{' '}
                  {formatDateTime(event.created_at)}
                </p>
                {Object.keys({ ...event.shares_before, ...event.shares_after }).map((id) => (
                  <p key={id}>
                    Оффер {id}: {event.shares_before?.[id] ?? '—'} → {event.shares_after?.[id] ?? '—'}
                  </p>
                ))}
              </div>
            ))}
        </section>
      ))}
      {query.hasNextPage && (
        <Button
          type="button"
          variant="outline"
          disabled={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          Загрузить ещё
        </Button>
      )}
    </div>
  );
}

export function HistorySheet({
  streamId,
  open,
  onOpenChange,
  triggerRef,
}: {
  streamId: number;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  triggerRef?: RefObject<HTMLButtonElement | null>;
}) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        onCloseAutoFocus={(event) => {
          if (triggerRef?.current) {
            event.preventDefault();
            triggerRef.current.focus();
          }
        }}
      >
        <SheetHeader>
          <SheetTitle>История</SheetTitle>
          <SheetDescription>История изменений потока</SheetDescription>
        </SheetHeader>
        {open && <Events streamId={streamId} />}
      </SheetContent>
    </Sheet>
  );
}
