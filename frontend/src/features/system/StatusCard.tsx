import { type ReactNode, useId } from 'react';

import { Card, CardContent, CardHeader } from '@/components/ui/card';
import { cn } from '@/lib/utils';

import type { Tone } from './tone';

const DOT_CLASSES: Record<Tone, string> = {
  success: 'bg-green-600',
  warning: 'bg-yellow-500',
  danger: 'bg-red-600',
  neutral: 'bg-gray-400',
};

export interface StatusCardProps {
  title: string;
  /** Главное значение карточки. */
  value: ReactNode;
  /** Цветной индикатор; без него карточка просто сообщает значение. */
  tone?: Tone;
  /** Подробности под значением. */
  children?: ReactNode;
}

export function StatusCard({ title, value, tone, children }: StatusCardProps) {
  const titleId = useId();
  return (
    <Card size="sm" role="group" aria-labelledby={titleId}>
      <CardHeader>
        <h2 id={titleId} className="text-sm font-medium text-muted-foreground">
          {title}
        </h2>
      </CardHeader>
      <CardContent className="space-y-1">
        <p className="flex items-center gap-2 text-base font-medium break-all">
          {tone && (
            <span
              aria-hidden="true"
              data-testid="status-indicator"
              data-tone={tone}
              className={cn('size-2.5 shrink-0 rounded-full', DOT_CLASSES[tone])}
            />
          )}
          {value}
        </p>
        {children && <div className="space-y-1 text-xs break-words text-muted-foreground">{children}</div>}
      </CardContent>
    </Card>
  );
}
