import { isApiError } from '@/api/errors';
import { CopyButton } from '@/components/CopyButton';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { shortRequestId } from '@/lib/format';

export interface LoadErrorProps {
  title: string;
  error: unknown;
  onRetry: () => void;
  retrying?: boolean;
}

/** Не удалось загрузить данные страницы: причина, код запроса и повтор. */
export function LoadError({ title, error, onRetry, retrying = false }: LoadErrorProps) {
  const apiError = isApiError(error) ? error : null;
  return (
    <Alert variant="destructive">
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription className="space-y-2">
        <p>{apiError?.detail ?? 'Неизвестная ошибка.'}</p>
        {apiError && (
          <p className="flex items-center gap-1">
            Код: {shortRequestId(apiError.requestId)}
            <CopyButton value={apiError.requestId} label="Скопировать код запроса" />
          </p>
        )}
        <Button type="button" variant="outline" size="sm" disabled={retrying} onClick={onRetry}>
          Повторить
        </Button>
      </AlertDescription>
    </Alert>
  );
}
