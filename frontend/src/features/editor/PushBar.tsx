import { useIsMutating } from '@tanstack/react-query';
import { LoaderCircle } from 'lucide-react';
import { useRef, useState } from 'react';

import { mutationKeys, usePush, useStreamAction } from '@/api/hooks';
import type { StreamView } from '@/api/types';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { showApiError } from '@/features/campaigns/show-api-error';

export function PushBar({ stream }: { stream: StreamView }) {
  const [open, setOpen] = useState(false);
  const pushRef = useRef<HTMLButtonElement>(null);
  const busy = useIsMutating({ mutationKey: mutationKeys.stream(stream.id) }) > 0;
  const push = usePush(stream.id);
  const action = useStreamAction(stream.id);
  const disabled = !stream.dirty || busy || !!stream.push || !!stream.readonly_reason;
  const publish = (confirmEmpty: boolean) =>
    push.mutate(confirmEmpty ? { confirm_empty: true } : {}, {
      onError: (error) => showApiError(error, 'Не удалось опубликовать поток.'),
    });

  return (
    <div className="flex gap-2 max-sm:sticky max-sm:bottom-0 max-sm:z-10 max-sm:bg-background max-sm:py-2">
      <Button
        ref={pushRef}
        type="button"
        disabled={disabled || stream.share_sum_invalid}
        onClick={() => {
          if (stream.offers.some((offer) => offer.status === 'active')) publish(false);
          else setOpen(true);
        }}
      >
        {push.isPending && <LoaderCircle aria-hidden className="animate-spin" />}Push
      </Button>
      <Button
        type="button"
        variant="outline"
        disabled={disabled}
        onClick={() =>
          action.mutate(
            { type: 'cancel' },
            {
              onError: (error) => showApiError(error, 'Не удалось изменить поток.'),
            },
          )
        }
      >
        Отменить
      </Button>
      <AlertDialog open={open} onOpenChange={setOpen}>
        <AlertDialogContent
          // Диалог открывается без Trigger, поэтому фокус на «Push» возвращаем сами.
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            pushRef.current?.focus();
          }}
        >
          <AlertDialogHeader>
            <AlertDialogTitle>Публикация пустого потока</AlertDialogTitle>
            <AlertDialogDescription>Трафик этого потока некуда будет отправлять</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Отмена</AlertDialogCancel>
            <AlertDialogAction onClick={() => publish(true)}>Опубликовать</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
