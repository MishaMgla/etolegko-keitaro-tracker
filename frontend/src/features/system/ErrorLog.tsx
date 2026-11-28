import { Loader2Icon, RefreshCwIcon } from 'lucide-react';
import { useId, useState } from 'react';

import { useSystemErrors } from '@/api/hooks';
import type { ErrorSource } from '@/api/types';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';

import { ErrorTable } from './ErrorTable';
import { LoadError } from './LoadError';
import { matchesPrefix, parseRequestIdSearch } from './request-id-search';

const SOURCE_OPTIONS: { value: ErrorSource | undefined; label: string }[] = [
  { value: undefined, label: 'Все' },
  { value: 'backend', label: 'Бэкенд' },
  { value: 'frontend', label: 'Фронт' },
];

function SourceFilter({
  value,
  onChange,
}: {
  value: ErrorSource | undefined;
  onChange: (value: ErrorSource | undefined) => void;
}) {
  return (
    <div role="group" aria-label="Источник" className="flex gap-1">
      {SOURCE_OPTIONS.map((option) => (
        <Button
          key={option.label}
          type="button"
          variant={option.value === value ? 'default' : 'outline'}
          aria-pressed={option.value === value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </Button>
      ))}
    </div>
  );
}

/** Журнал ошибок бэкенда и фронта: фильтр по источнику, поиск по коду запроса, подгрузка по курсору. */
export function ErrorLog() {
  const headingId = useId();
  const searchId = useId();
  const hintId = useId();
  const [source, setSource] = useState<ErrorSource | undefined>(undefined);
  const [search, setSearch] = useState('');
  const { full, prefix } = parseRequestIdSearch(search);

  const {
    data,
    error,
    isPending,
    isFetching,
    isFetchingNextPage,
    isFetchNextPageError,
    hasNextPage,
    fetchNextPage,
    refetch,
  } = useSystemErrors({ source, requestId: full });
  const items = data?.pages.flatMap((page) => page.items) ?? [];

  let hint = 'Полный код ищется по всему журналу, начало кода — подсвечивается в загруженных записях.';
  if (full) {
    hint = 'Поиск по полному коду во всём журнале.';
  } else if (prefix && data) {
    const found = items.filter((item) => matchesPrefix(item.request_id, prefix)).length;
    hint = `Подсвечено в загруженных записях: ${found}.`;
    if (found === 0 && hasNextPage) {
      hint += ' Загрузите ещё записи или вставьте полный код.';
    }
  }

  let emptyText = 'Ошибок нет.';
  if (full) {
    emptyText = source ? 'С этим кодом и источником ошибок нет.' : 'Ошибок с этим кодом нет.';
  }

  return (
    <section aria-labelledby={headingId} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 id={headingId} className="text-lg font-semibold">
            Журнал ошибок
          </h2>
          <p className="text-sm text-muted-foreground">Хранится 7 дней, новые записи сверху.</p>
        </div>
        <Button type="button" variant="outline" disabled={isFetching} onClick={() => void refetch()}>
          <RefreshCwIcon />
          Обновить
        </Button>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <SourceFilter value={source} onChange={setSource} />
        <div className="min-w-64 flex-1 space-y-1">
          <Label htmlFor={searchId}>Код запроса</Label>
          <Input
            id={searchId}
            type="search"
            autoComplete="off"
            spellCheck={false}
            placeholder="Полный код или первые 8 символов"
            aria-describedby={hintId}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
      </div>
      <p id={hintId} aria-live="polite" className="text-xs text-muted-foreground">
        {hint}
      </p>

      {isPending && (
        <div role="status" aria-label="Загружаем журнал" className="space-y-2">
          <Skeleton className="h-8" />
          <Skeleton className="h-8" />
          <Skeleton className="h-8" />
        </div>
      )}
      {error && !isFetchNextPageError && (
        <LoadError
          title={data ? 'Не удалось обновить журнал ошибок' : 'Не удалось загрузить журнал ошибок'}
          error={error}
          retrying={isFetching}
          onRetry={() => void refetch()}
        />
      )}
      {data &&
        (items.length > 0 ? (
          // Смена фильтра закрывает раскрытые строки.
          <ErrorTable key={`${source}:${full}`} items={items} highlightPrefix={prefix} />
        ) : (
          <p className="text-sm text-muted-foreground">{emptyText}</p>
        ))}
      {isFetchNextPageError && (
        <LoadError
          title="Не удалось загрузить следующие записи"
          error={error}
          retrying={isFetching}
          onRetry={() => void fetchNextPage()}
        />
      )}
      {hasNextPage && !isFetchNextPageError && (
        <Button type="button" variant="outline" disabled={isFetching} onClick={() => void fetchNextPage()}>
          {isFetchingNextPage && <Loader2Icon className="animate-spin" />}
          Загрузить ещё
        </Button>
      )}
    </section>
  );
}
