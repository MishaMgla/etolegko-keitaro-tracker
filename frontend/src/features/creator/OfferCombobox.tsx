import { ChevronsUpDownIcon, Loader2Icon, RefreshCwIcon, XIcon } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import { toast } from 'sonner';

import { isApiError } from '@/api/errors';
import { useOffers, useOffersStatus, useRefreshOffers } from '@/api/hooks';
import type { OfferItem } from '@/api/types';
import { CopyButton } from '@/components/CopyButton';
import { Button } from '@/components/ui/button';
import { Command, CommandInput, CommandItem, CommandList } from '@/components/ui/command';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { formatDateTime, shortRequestId } from '@/lib/format';

const SEARCH_DEBOUNCE_MS = 250;
/** Дольше обычного: пользователю нужно успеть скопировать код запроса. */
const ERROR_TOAST_MS = 10_000;

/** Значение, которое не менялось `delay` миллисекунд. */
function useDebouncedValue<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

/** «ID · название · страны». */
function offerLabel({ id, name, countries }: OfferItem): string {
  return [id, name, countries.join(', ') || '—'].join(' · ');
}

function RequestCode({ requestId }: { requestId: string }) {
  return (
    <span className="flex items-center gap-1">
      Код: {shortRequestId(requestId)}
      <CopyButton value={requestId} label="Скопировать код запроса" />
    </span>
  );
}

function showRefreshError(error: unknown) {
  if (!isApiError(error)) {
    toast.error('Не удалось обновить каталог.');
    return;
  }
  toast.error(error.detail, {
    description: <RequestCode requestId={error.requestId} />,
    duration: ERROR_TOAST_MS,
  });
}

interface CatalogFooterProps {
  /** Время синхронизации из ответа поиска: поиск мог сам обновить каталог. */
  searchSyncedAt: string | null | undefined;
  refreshing: boolean;
  onRefresh: () => void;
}

/** Состояние кэша каталога и его обновление (CAT-1). */
function CatalogFooter({ searchSyncedAt, refreshing, onRefresh }: CatalogFooterProps) {
  const status = useOffersStatus();
  // Берём более позднее из двух: моменты приходят в ISO 8601 и сравниваются как строки.
  const syncedAt = [status.data?.synced_at, searchSyncedAt].filter(Boolean).sort().at(-1);

  let summary = 'Каталог ещё не синхронизирован';
  if (syncedAt) {
    summary = `Синхронизирован: ${formatDateTime(syncedAt)}`;
    if (status.data) {
      summary += ` · офферов: ${status.data.count}`;
    }
  } else if (status.isPending) {
    summary = 'Проверяем время синхронизации…';
  } else if (status.isError) {
    summary = 'Время синхронизации неизвестно';
  }

  return (
    <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t p-2">
      <div aria-live="polite" className="min-w-0 text-xs text-muted-foreground">
        <p>{summary}</p>
        {status.data?.last_error && (
          <p className="line-clamp-2 break-all text-destructive">
            Ошибка последнего обновления: {status.data.last_error}
          </p>
        )}
      </div>
      {/* `aria-disabled`, а не `disabled`: кнопка не теряет фокус на время запроса. */}
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="aria-disabled:opacity-50"
        aria-disabled={refreshing}
        aria-busy={refreshing}
        onClick={onRefresh}
      >
        {refreshing ? <Loader2Icon aria-hidden className="animate-spin" /> : <RefreshCwIcon aria-hidden />}
        Обновить каталог
      </Button>
    </div>
  );
}

export interface OfferComboboxProps {
  /** ID выбранного оффера. */
  value: number | null;
  onChange: (offer: OfferItem | null) => void;
  /** Не предлагать офферы, уже привязанные к этому потоку. */
  excludeStreamId?: number;
  invalid?: boolean;
  /** `id` кнопки, открывающей список, — для `<label htmlFor>`. */
  id?: string;
}

export function OfferCombobox({ value, onChange, excludeStreamId, invalid = false, id }: OfferComboboxProps) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  // `value` — только ID, поэтому название и страны выбранного оффера запоминаем сами.
  const [picked, setPicked] = useState<OfferItem | null>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const valueId = useId();

  const query = search.trim();
  const debouncedQuery = useDebouncedValue(query, SEARCH_DEBOUNCE_MS);
  const offers = useOffers(debouncedQuery, excludeStreamId);
  const refresh = useRefreshOffers();

  // Пока идёт пауза после ввода, старые результаты не показываем: Enter выбрал бы не то.
  const settled = query !== '' && query === debouncedQuery;
  const items = settled ? (offers.data?.items ?? []) : [];
  const searchError = settled && !offers.data ? offers.error : null;

  let message = '';
  if (query === '') {
    message = 'Введите название или ID оффера';
  } else if (!settled || offers.isPending) {
    message = 'Поиск…';
  } else if (offers.data) {
    message = items.length > 0 ? `Найдено: ${items.length}` : 'Ничего не найдено';
  }

  let selectedLabel = 'Выберите оффер';
  if (value !== null) {
    selectedLabel = picked?.id === value ? offerLabel(picked) : `Оффер с ID ${value}`;
  }

  function handleOpenChange(next: boolean) {
    setOpen(next);
    if (!next) {
      setSearch('');
    }
  }

  function select(offer: OfferItem) {
    setPicked(offer);
    handleOpenChange(false);
    onChange(offer);
  }

  function clear() {
    // Кнопка очистки исчезнет: фокус возвращаем на выбор оффера.
    triggerRef.current?.focus();
    setPicked(null);
    onChange(null);
  }

  function handleRefresh() {
    if (!refresh.isPending) {
      // Не `mutate(…, { onError })`: сообщить об ошибке нужно, даже если компонент уже убран.
      refresh.mutateAsync().catch(showRefreshError);
    }
  }

  function retrySearch() {
    inputRef.current?.focus();
    void offers.refetch();
  }

  return (
    <div className="flex min-w-0 items-center gap-1">
      <Popover open={open} onOpenChange={handleOpenChange}>
        <PopoverTrigger asChild>
          <Button
            ref={triggerRef}
            id={id}
            type="button"
            variant="outline"
            className="min-w-0 flex-1 justify-between font-normal"
            aria-invalid={invalid || undefined}
            // Подпись поля заменяет содержимое кнопки, поэтому выбранное идёт описанием.
            aria-describedby={valueId}
          >
            <span id={valueId} className={value === null ? 'truncate text-muted-foreground' : 'truncate'}>
              {selectedLabel}
            </span>
            <ChevronsUpDownIcon aria-hidden className="opacity-50" />
          </Button>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          collisionPadding={8}
          aria-label="Выбор оффера"
          className="max-h-(--radix-popover-content-available-height) w-(--radix-popover-trigger-width) max-w-[calc(100vw-1rem)] min-w-[min(20rem,calc(100vw-1rem))] gap-0 overflow-y-auto p-0"
        >
          <Command shouldFilter={false} label="Поиск оффера" className="min-h-36">
            <CommandInput
              ref={inputRef}
              value={search}
              onValueChange={setSearch}
              placeholder="Название или ID"
            />
            <p
              role="status"
              className={
                items.length > 0 || !message
                  ? 'sr-only'
                  : 'px-3 py-4 text-center text-sm text-muted-foreground'
              }
            >
              {message}
            </p>
            <CommandList label="Офферы" className="min-h-0 flex-initial">
              {items.map((offer) => (
                <CommandItem
                  key={offer.id}
                  value={String(offer.id)}
                  data-checked={offer.id === value}
                  onSelect={() => select(offer)}
                >
                  <span className="min-w-0 break-words">{offerLabel(offer)}</span>
                  {offer.id === value && <span className="sr-only">, выбран</span>}
                </CommandItem>
              ))}
            </CommandList>
          </Command>
          {/* Кнопки — вне `Command`: он перехватывает Enter, чтобы выбрать пункт списка. */}
          {searchError && (
            <div role="alert" className="flex shrink-0 flex-col items-start gap-1 px-3 pb-3 text-sm">
              <p className="break-words text-destructive">
                Не удалось выполнить поиск.{' '}
                {isApiError(searchError) ? searchError.detail : searchError.message}
              </p>
              {isApiError(searchError) && <RequestCode requestId={searchError.requestId} />}
              <Button type="button" variant="outline" size="sm" onClick={retrySearch}>
                Повторить
              </Button>
            </div>
          )}
          <CatalogFooter
            searchSyncedAt={offers.data?.synced_at}
            refreshing={refresh.isPending}
            onRefresh={handleRefresh}
          />
        </PopoverContent>
      </Popover>
      {value !== null && (
        <Button type="button" variant="ghost" size="icon" aria-label="Очистить выбор оффера" onClick={clear}>
          <XIcon aria-hidden />
        </Button>
      )}
    </div>
  );
}
