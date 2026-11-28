import { useSystemStatus } from '@/api/hooks';
import type { LastKeitaroCall, SystemStatus } from '@/api/types';
import { Skeleton } from '@/components/ui/skeleton';
import { formatDateTime } from '@/lib/format';

import { keitaroCallState } from './keitaro-call-state';
import { LoadError } from './LoadError';
import { StatusCard } from './StatusCard';

const GRID_CLASSES = 'grid gap-3 sm:grid-cols-2 lg:grid-cols-3';
const SKELETON_COUNT = 6;

function KeitaroCard({ call }: { call: LastKeitaroCall | null }) {
  const { tone, label } = keitaroCallState(call);
  return (
    <StatusCard title="Последний вызов Keitaro" tone={tone} value={label}>
      {call && (
        <>
          <p>
            {call.method} {call.path_template}
          </p>
          <p>
            {call.status === null ? 'без статуса' : `HTTP ${call.status}`} · {Math.round(call.duration_ms)} мс
          </p>
          <p>{formatDateTime(call.at)}</p>
          {call.error && <p className="line-clamp-3">{call.error}</p>}
        </>
      )}
    </StatusCard>
  );
}

function Cards({ status }: { status: SystemStatus }) {
  const dbOk = status.db === 'ok';
  const { backend, frontend } = status.errors_24h;
  return (
    <div className={GRID_CLASSES}>
      <StatusCard
        title="База данных"
        tone={dbOk ? 'success' : 'danger'}
        value={dbOk ? 'Доступна' : 'Недоступна'}
      />
      <StatusCard
        title="Миграции"
        value={status.migration_revision ? `Ревизия ${status.migration_revision}` : 'Ревизия неизвестна'}
      />
      <KeitaroCard call={status.last_keitaro_call} />
      <StatusCard title="Профиль" value={status.profile}>
        <p>Keitaro: {status.keitaro_base_url}</p>
      </StatusCard>
      <StatusCard title="Версия" value={status.version} />
      <StatusCard title="Ошибки за 24 часа" value={backend + frontend}>
        <p>
          Бэкенд: {backend} · Фронт: {frontend}
        </p>
      </StatusCard>
    </div>
  );
}

/** Состояние сервиса. Обновляется раз в 30 с, пока открыта страница «Система». */
export function StatusCards() {
  const { data, error, dataUpdatedAt, isPending, isFetching, refetch } = useSystemStatus({ poll: true });

  if (isPending) {
    return (
      <div role="status" aria-label="Загружаем состояние" className={GRID_CLASSES}>
        {Array.from({ length: SKELETON_COUNT }, (_, index) => (
          <Skeleton key={index} className="h-24" />
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {error && (
        <LoadError
          title={
            data
              ? `Не удалось обновить состояние. Показаны данные на ${formatDateTime(new Date(dataUpdatedAt).toISOString())}`
              : 'Не удалось получить состояние'
          }
          error={error}
          retrying={isFetching}
          onRetry={() => void refetch()}
        />
      )}
      {data && <Cards status={data} />}
    </div>
  );
}
