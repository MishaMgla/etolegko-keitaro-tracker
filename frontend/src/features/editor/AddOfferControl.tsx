import { useIsMutating } from '@tanstack/react-query';
import { useId, useState } from 'react';

import { mutationKeys, useStreamAction } from '@/api/hooks';
import { Button } from '@/components/ui/button';
import { showApiError } from '@/features/campaigns/show-api-error';
import { OfferCombobox } from '@/features/creator/OfferCombobox';

export function AddOfferControl({ streamId, disabled = false }: { streamId: number; disabled?: boolean }) {
  const [offerId, setOfferId] = useState<number | null>(null);
  const id = useId();
  const action = useStreamAction(streamId);
  const busy = useIsMutating({ mutationKey: mutationKeys.stream(streamId) }) > 0;

  return (
    <div className="flex flex-wrap items-end gap-2">
      <fieldset
        key={String(busy || disabled)}
        disabled={busy || disabled}
        className="min-w-0 flex-1 space-y-1"
      >
        <label htmlFor={id} className="text-sm">
          Оффер
        </label>
        <OfferCombobox
          id={id}
          value={offerId}
          onChange={(offer) => setOfferId(offer?.id ?? null)}
          excludeStreamId={streamId}
        />
      </fieldset>
      <Button
        type="button"
        disabled={disabled || busy || offerId === null}
        onClick={() => {
          if (offerId !== null)
            action.mutate(
              { type: 'add', offerId },
              {
                onSuccess: () => setOfferId(null),
                onError: (error) => showApiError(error, 'Не удалось добавить оффер.'),
              },
            );
        }}
      >
        Добавить
      </Button>
    </div>
  );
}
