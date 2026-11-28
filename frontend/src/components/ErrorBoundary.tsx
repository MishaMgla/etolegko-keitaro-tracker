import { Component, type ErrorInfo, type ReactNode } from 'react';

import { lastRequestId } from '@/api/client';
import { CopyButton } from '@/components/CopyButton';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { shortRequestId } from '@/lib/format';
import { report } from '@/lib/logger';

/** Стек компонентов бывает длинным, а слишком большой `context` логгер отбрасывает целиком. */
const MAX_COMPONENT_STACK_LENGTH = 2000;

export interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  /** Отдельный флаг: брошено может быть что угодно, в том числе `undefined`. */
  failed: boolean;
  /** Код последнего запроса на момент падения: более поздние запросы к нему не относятся. */
  requestId: string | null;
}

/** Вместо упавшего дерева показывает экран ошибки и сообщает о ней в логгер. */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { failed: false, requestId: null };

  static getDerivedStateFromError(): ErrorBoundaryState {
    return { failed: true, requestId: lastRequestId() };
  }

  componentDidCatch(error: unknown, { componentStack }: ErrorInfo): void {
    const { message, stack } = error instanceof Error ? error : new Error(String(error));
    report({
      level: 'error',
      message,
      stack,
      request_id: lastRequestId(),
      context: {
        source: 'ErrorBoundary',
        componentStack: componentStack?.slice(0, MAX_COMPONENT_STACK_LENGTH),
      },
    });
  }

  render() {
    const { failed, requestId } = this.state;
    if (!failed) {
      return this.props.children;
    }
    return (
      <Alert variant="destructive">
        <AlertTitle role="heading" aria-level={1}>
          Что-то пошло не так
        </AlertTitle>
        <AlertDescription className="space-y-3">
          <p>Страницу не удалось показать. Перезагрузите её.</p>
          {requestId && (
            <div className="flex items-center gap-1">
              <span>
                Код последнего запроса: <code>{shortRequestId(requestId)}</code>
              </span>
              <CopyButton value={requestId} label="Скопировать код запроса" />
            </div>
          )}
          <Button type="button" variant="outline" onClick={() => window.location.reload()}>
            Перезагрузить
          </Button>
        </AlertDescription>
      </Alert>
    );
  }
}
