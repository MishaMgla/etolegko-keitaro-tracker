import { useIsMutating } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useParams } from 'react-router';

import { mutationKeys, useFetchCampaign, useRecheck, useStreamAction } from '@/api/hooks';
import type { StreamView } from '@/api/types';
import { Alert, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { showApiError } from '@/features/campaigns/show-api-error';

const readonlyText = {
  deleted_in_keitaro: 'Поток удалён в Keitaro.',
  campaign_deleted: 'Кампания удалена в Keitaro.',
  has_duplicates: 'В потоке есть повторяющиеся офферы.',
  invalid_remote_state: 'Состояние потока в Keitaro некорректно.',
};

export function StreamBanners({ stream }: { stream: StreamView }) {
  const { id } = useParams();
  const fetchCampaign = useFetchCampaign(Number(id));
  const recheck = useRecheck(stream.id);
  const action = useStreamAction(stream.id);
  const busy = useIsMutating({ mutationKey: mutationKeys.stream(stream.id) }) > 0;
  const until = stream.push?.settling_until;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!until) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [until]);
  const seconds = until ? Math.max(0, Math.ceil((Date.parse(until) - now) / 1000)) : 0;
  const conflict = stream.last_push_error?.code === 'push_conflict';

  return (
    <div className="space-y-2">
      {conflict && (
        <Alert>
          <AlertTitle>Поток изменён в Keitaro</AlertTitle>
          <Button
            type="button"
            disabled={busy || fetchCampaign.isPending || !id}
            onClick={() =>
              fetchCampaign.mutate(undefined, {
                onError: (error) => showApiError(error, 'Не удалось получить потоки.'),
              })
            }
          >
            Получить потоки
          </Button>
        </Alert>
      )}
      {stream.push && !until && !stream.push.outcome_unknown && (
        <Alert>
          <AlertTitle>Публикация выполняется</AlertTitle>
          <span>Правки станут доступны, когда она закончится.</span>
        </Alert>
      )}
      {stream.push && (!!until || stream.push.outcome_unknown) && (
        <Alert>
          <AlertTitle>
            {seconds > 0
              ? 'Проверяем публикацию'
              : until
                ? 'Исход публикации неизвестен'
                : 'Публикация прервана'}
          </AlertTitle>
          {seconds > 0 ? (
            <span>Осталось: {seconds} сек.</span>
          ) : (
            <Button
              type="button"
              disabled={busy}
              onClick={() =>
                recheck.mutate(undefined, {
                  onError: (error) => showApiError(error, 'Не удалось проверить публикацию.'),
                })
              }
            >
              Проверить ещё раз
            </Button>
          )}
        </Alert>
      )}
      {stream.readonly_reason && (
        <Alert>
          <AlertTitle>Только чтение</AlertTitle>
          {readonlyText[stream.readonly_reason]}
        </Alert>
      )}
      {stream.share_sum_invalid && (
        <Alert>
          <AlertTitle>Неверная сумма долей: {stream.active_share_sum}%</AlertTitle>
          <Button
            type="button"
            disabled={busy || !!stream.readonly_reason || !!stream.push}
            onClick={() =>
              action.mutate(
                { type: 'normalize' },
                { onError: (error) => showApiError(error, 'Не удалось изменить поток.') },
              )
            }
          >
            Выровнять доли
          </Button>
        </Alert>
      )}
      {stream.last_push_error && !conflict && (
        <Alert variant="destructive">
          <AlertTitle>Ошибка последней публикации</AlertTitle>
          {stream.last_push_error.detail}
        </Alert>
      )}
    </div>
  );
}
