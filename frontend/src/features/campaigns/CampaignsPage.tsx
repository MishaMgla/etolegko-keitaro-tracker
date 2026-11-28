import { PlusIcon } from 'lucide-react';
import { Link } from 'react-router';

import { useCampaigns, useRefreshCampaigns } from '@/api/hooks';
import type { CampaignList } from '@/api/types';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { formatDateTime } from '@/lib/format';

import { CampaignsTable } from './CampaignsTable';
import { LoadError } from './LoadError';
import { RefreshButton } from './RefreshButton';
import { showApiError } from './show-api-error';

/** Бэкенд не смог обновить список и ответил кэшем. */
function StaleAlert({ list }: { list: CampaignList }) {
  return (
    <Alert className="border-yellow-500 bg-yellow-50">
      <AlertTitle>Список может быть устаревшим</AlertTitle>
      <AlertDescription className="text-foreground">
        <p>
          Не удалось обновить список из Keitaro, показаны сохранённые данные (получены:{' '}
          {formatDateTime(list.listed_at)}).
        </p>
        {list.stale_reason && <p className="break-words">Причина: {list.stale_reason}</p>}
      </AlertDescription>
    </Alert>
  );
}

export function CampaignsPage() {
  const campaigns = useCampaigns();
  const refresh = useRefreshCampaigns();
  const list = campaigns.data;

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-semibold">Кампании</h1>
        <div className="flex gap-2">
          <RefreshButton
            label="Обновить"
            pending={refresh.isPending}
            onClick={() =>
              refresh.mutate(undefined, {
                onError: (error) => showApiError(error, 'Не удалось обновить список кампаний.'),
              })
            }
          />
          <Button asChild>
            <Link to="/create">
              <PlusIcon aria-hidden />
              Создать
            </Link>
          </Button>
        </div>
      </div>

      {campaigns.isError && (
        <LoadError
          title="Не удалось загрузить список кампаний"
          error={campaigns.error}
          onRetry={() => void campaigns.refetch()}
        />
      )}
      {campaigns.isPending && (
        <div role="status" aria-label="Загрузка списка кампаний" className="space-y-2">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      )}
      {list?.stale && <StaleAlert list={list} />}
      {list &&
        (list.items.length > 0 ? (
          <CampaignsTable campaigns={list.items} />
        ) : (
          <p className="text-muted-foreground">Кампаний пока нет.</p>
        ))}
    </section>
  );
}
