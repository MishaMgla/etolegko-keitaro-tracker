import type { ReactNode } from 'react';

import { isApiError } from '@/api/errors';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';

import { RequestCode } from './RequestCode';

export interface LoadErrorProps {
  title: string;
  error: unknown;
  onRetry: () => void;
  /** Дополнительные действия рядом с «Повторить». */
  children?: ReactNode;
}

/** Не удалось прочитать данные страницы: причина, код запроса и повтор. */
export function LoadError({ title, error, onRetry, children }: LoadErrorProps) {
  return (
    <Alert variant="destructive">
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription className="space-y-2">
        {isApiError(error) && (
          <>
            <span className="block">{error.detail}</span>
            <RequestCode requestId={error.requestId} />
          </>
        )}
        <span className="flex flex-wrap items-center gap-3">
          <Button type="button" variant="outline" size="sm" onClick={onRetry}>
            Повторить
          </Button>
          {children}
        </span>
      </AlertDescription>
    </Alert>
  );
}
