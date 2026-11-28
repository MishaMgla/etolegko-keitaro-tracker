import { ChevronDownIcon, ChevronRightIcon } from 'lucide-react';
import { Fragment, useId, useState } from 'react';

import type { ErrorEventItem, ErrorSource } from '@/api/types';
import { CopyButton } from '@/components/CopyButton';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { formatDateTime, shortRequestId } from '@/lib/format';
import { cn } from '@/lib/utils';

import { matchesPrefix } from './request-id-search';

const SOURCE_LABELS: Record<ErrorSource, string> = { backend: 'Бэкенд', frontend: 'Фронт' };
const SEVERE_LEVELS = new Set(['error', 'critical', 'fatal']);
const COLUMN_COUNT = 6;

function RequestCode({ requestId, prefix }: { requestId: string; prefix?: string }) {
  const short = shortRequestId(requestId);
  const marked = matchesPrefix(requestId, prefix) ? Math.min(prefix!.length, short.length) : 0;
  return (
    <span className="flex items-center gap-1">
      <code title={requestId}>
        {marked > 0 && <mark className="bg-yellow-300 text-foreground">{short.slice(0, marked)}</mark>}
        {short.slice(marked)}
      </code>
      <CopyButton value={requestId} label="Скопировать код запроса" />
    </span>
  );
}

function CodeBlock({ title, text }: { title: string; text: string }) {
  return (
    <div className="space-y-1">
      <h3 className="font-medium">{title}</h3>
      <pre className="max-h-80 overflow-auto rounded-md bg-muted p-2 text-xs break-all whitespace-pre-wrap">
        {text}
      </pre>
    </div>
  );
}

function ErrorDetails({ item }: { item: ErrorEventItem }) {
  const facts = [
    ['Полный код запроса', item.request_id],
    ['Путь', item.path],
    ['Повторов', String(item.count)],
    ['Браузер', item.user_agent],
  ].filter((fact): fact is [string, string] => Boolean(fact[1]));

  return (
    <div className="space-y-3">
      {/* Сообщение в строке таблицы может быть длинным — здесь переносы сохраняются. */}
      <CodeBlock title="Сообщение" text={item.message} />
      <dl className="grid gap-x-3 gap-y-1 sm:grid-cols-[auto_1fr]">
        {facts.map(([name, value]) => (
          <Fragment key={name}>
            <dt className="text-muted-foreground">{name}</dt>
            <dd className="break-all">{value}</dd>
          </Fragment>
        ))}
      </dl>
      {item.stack ? <CodeBlock title="Стек" text={item.stack} /> : <p>Стек не записан.</p>}
      {item.context && <CodeBlock title="Контекст" text={JSON.stringify(item.context, null, 2)} />}
    </div>
  );
}

interface ErrorRowProps {
  item: ErrorEventItem;
  expanded: boolean;
  onToggle: () => void;
  highlightPrefix?: string;
}

function ErrorRow({ item, expanded, onToggle, highlightPrefix }: ErrorRowProps) {
  const messageId = useId();
  const detailsId = useId();
  const highlighted = matchesPrefix(item.request_id, highlightPrefix);

  return (
    <>
      <TableRow
        data-highlighted={highlighted || undefined}
        className={cn(highlighted && 'bg-yellow-100 hover:bg-yellow-100')}
      >
        <TableCell>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label={expanded ? 'Скрыть подробности' : 'Показать подробности'}
            aria-describedby={messageId}
            aria-expanded={expanded}
            aria-controls={expanded ? detailsId : undefined}
            onClick={onToggle}
          >
            {expanded ? <ChevronDownIcon /> : <ChevronRightIcon />}
          </Button>
        </TableCell>
        <TableCell>{formatDateTime(item.created_at)}</TableCell>
        <TableCell>{SOURCE_LABELS[item.source]}</TableCell>
        <TableCell>
          <Badge variant={SEVERE_LEVELS.has(item.level.toLowerCase()) ? 'destructive' : 'outline'}>
            {item.level}
          </Badge>
        </TableCell>
        <TableCell className="w-full min-w-56 whitespace-normal">
          <span id={messageId} className="line-clamp-2 wrap-anywhere">
            {item.message}
          </span>
          {item.count > 1 && <span className="text-xs text-muted-foreground">Повторов: {item.count}</span>}
        </TableCell>
        <TableCell>
          {item.request_id ? <RequestCode requestId={item.request_id} prefix={highlightPrefix} /> : '—'}
        </TableCell>
      </TableRow>
      {expanded && (
        <TableRow id={detailsId} className="hover:bg-transparent">
          <TableCell colSpan={COLUMN_COUNT} className="whitespace-normal">
            <ErrorDetails item={item} />
          </TableCell>
        </TableRow>
      )}
    </>
  );
}

export interface ErrorTableProps {
  items: ErrorEventItem[];
  /** Начало `request_id`: подходящие строки подсвечиваются. */
  highlightPrefix?: string;
}

export function ErrorTable({ items, highlightPrefix }: ErrorTableProps) {
  const [expanded, setExpanded] = useState<ReadonlySet<number>>(new Set());

  function toggle(id: number) {
    setExpanded((current) => {
      const next = new Set(current);
      if (!next.delete(id)) {
        next.add(id);
      }
      return next;
    });
  }

  return (
    <Table aria-label="Ошибки">
      <TableHeader>
        <TableRow>
          <TableHead>
            <span className="sr-only">Подробности</span>
          </TableHead>
          <TableHead>Время</TableHead>
          <TableHead>Источник</TableHead>
          <TableHead>Уровень</TableHead>
          <TableHead>Сообщение</TableHead>
          <TableHead>Код запроса</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {items.map((item) => (
          <ErrorRow
            key={item.id}
            item={item}
            expanded={expanded.has(item.id)}
            onToggle={() => toggle(item.id)}
            highlightPrefix={highlightPrefix}
          />
        ))}
      </TableBody>
    </Table>
  );
}
