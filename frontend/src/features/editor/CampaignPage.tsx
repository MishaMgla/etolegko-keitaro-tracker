import { Link, useParams } from 'react-router';

import { useCampaign, useFetchCampaign } from '@/api/hooks';
import type { CampaignView } from '@/api/types';
import { Skeleton } from '@/components/ui/skeleton';
import { CampaignFlags } from '@/features/campaigns/CampaignFlags';
import { CampaignUrl } from '@/features/campaigns/CampaignUrl';
import { LoadError } from '@/features/campaigns/LoadError';
import { RefreshButton } from '@/features/campaigns/RefreshButton';
import { showApiError } from '@/features/campaigns/show-api-error';
import { formatDateTime } from '@/lib/format';

import { StreamCard } from './StreamCard';

const TITLE_CLASS = 'text-2xl font-semibold break-words';

function BackLink() {
  return (
    <Link to="/" className="text-foreground underline underline-offset-4">
      К списку кампаний
    </Link>
  );
}

interface CampaignHeaderProps {
  campaign: CampaignView;
  fetching: boolean;
  onFetch: () => void;
}

function CampaignHeader({ campaign, fetching, onFetch }: CampaignHeaderProps) {
  return (
    <header className="space-y-2">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h1 className={`min-w-0 ${TITLE_CLASS}`}>{campaign.name}</h1>
        <RefreshButton label="Получить потоки" pending={fetching} onClick={onFetch} />
      </div>
      <CampaignFlags campaign={campaign} />
      <CampaignUrl url={campaign.url} />
      <p className="text-sm text-muted-foreground">
        ID: {campaign.id} · Потоки получены: {formatDateTime(campaign.fetched_at)}
      </p>
    </header>
  );
}

function Campaign({ id }: { id: number }) {
  const query = useCampaign(id);
  const fetchStreams = useFetchCampaign(id);
  const campaign = query.data;
  const streams = campaign && [...campaign.streams].sort((a, b) => a.position - b.position || a.id - b.id);

  return (
    <section className="space-y-4">
      {campaign ? (
        <CampaignHeader
          campaign={campaign}
          fetching={fetchStreams.isPending}
          onFetch={() =>
            fetchStreams.mutate(undefined, {
              onError: (error) => showApiError(error, 'Не удалось получить потоки.'),
            })
          }
        />
      ) : (
        <h1 className={TITLE_CLASS}>Кампания</h1>
      )}

      {query.isError && (
        <LoadError
          title="Не удалось загрузить кампанию"
          error={query.error}
          onRetry={() => void query.refetch()}
        >
          <BackLink />
        </LoadError>
      )}
      {query.isPending && (
        <div role="status" aria-label="Загрузка кампании" className="space-y-3">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-32 w-full" />
        </div>
      )}
      {streams &&
        (streams.length > 0 ? (
          streams.map((stream) => <StreamCard key={stream.id} stream={stream} />)
        ) : (
          <p className="text-muted-foreground">У кампании нет потоков.</p>
        ))}
    </section>
  );
}

/** ID кампании из адреса; `null`, если это не положительное целое число. */
function parseCampaignId(value: string | undefined): number | null {
  const id = value && /^\d+$/.test(value) ? Number(value) : 0;
  return Number.isSafeInteger(id) && id > 0 ? id : null;
}

export function CampaignPage() {
  const id = parseCampaignId(useParams().id);
  if (id === null) {
    return (
      <section className="space-y-2">
        <h1 className={TITLE_CLASS}>Кампания</h1>
        <p>Некорректный адрес кампании.</p>
        <p>
          <BackLink />
        </p>
      </section>
    );
  }
  // Ключ: состояние запросов одной кампании не переносится на другую.
  return <Campaign key={id} id={id} />;
}
