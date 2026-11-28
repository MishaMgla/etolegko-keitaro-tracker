import { useIsMutating } from '@tanstack/react-query';
import { MoreHorizontalIcon, PinIcon, PinOffIcon } from 'lucide-react';

import { mutationKeys, useStreamAction } from '@/api/hooks';
import type { OfferRow } from '@/api/types';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { showApiError } from '@/features/campaigns/show-api-error';

export function OfferActions({
  row,
  streamId,
  disabled = false,
}: {
  row: OfferRow;
  streamId: number;
  disabled?: boolean;
}) {
  const action = useStreamAction(streamId);
  const busy = useIsMutating({ mutationKey: mutationKeys.stream(streamId) }) > 0;
  if (row.status === 'disabled') return null;
  const run = (type: 'pin' | 'unpin' | 'remove' | 'restore') =>
    action.mutate(
      { type, offerId: row.offer_id },
      { onError: (error) => showApiError(error, 'Не удалось изменить оффер.') },
    );
  const menu = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Действия оффера"
          disabled={disabled || busy}
          className="sm:hidden"
        >
          <MoreHorizontalIcon aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {row.status === 'active' ? (
          <>
            <DropdownMenuItem disabled={disabled || busy} onSelect={() => run(row.pinned ? 'unpin' : 'pin')}>
              {row.pinned ? 'Открепить' : 'Закрепить'}
            </DropdownMenuItem>
            <DropdownMenuItem disabled={disabled || busy} onSelect={() => run('remove')}>
              Удалить
            </DropdownMenuItem>
          </>
        ) : (
          <DropdownMenuItem disabled={disabled || busy || !row.in_catalog} onSelect={() => run('restore')}>
            Вернуть{!row.in_catalog && ' — Оффера нет в каталоге'}
          </DropdownMenuItem>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
  if (row.status === 'removed') {
    const button = (
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={disabled || busy || !row.in_catalog}
        onClick={() => run('restore')}
      >
        Вернуть
      </Button>
    );
    return (
      <>
        {menu}
        <span className="max-sm:hidden">
          {row.in_catalog ? (
            button
          ) : (
            <Tooltip>
              <TooltipTrigger asChild>
                <span tabIndex={0}>{button}</span>
              </TooltipTrigger>
              <TooltipContent>Оффера нет в каталоге</TooltipContent>
            </Tooltip>
          )}
        </span>
      </>
    );
  }
  return (
    <>
      {menu}
      <div className="inline-flex gap-1 max-sm:hidden">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={row.pinned ? 'Открепить' : 'Закрепить'}
          disabled={disabled || busy}
          onClick={() => run(row.pinned ? 'unpin' : 'pin')}
        >
          {row.pinned ? <PinOffIcon aria-hidden /> : <PinIcon aria-hidden />}
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={disabled || busy}
          onClick={() => run('remove')}
        >
          Удалить
        </Button>
      </div>
    </>
  );
}
