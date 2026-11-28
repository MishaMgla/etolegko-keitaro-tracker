import { toast } from 'sonner';

import { isApiError } from '@/api/errors';

import { RequestCode } from './RequestCode';

/** Дольше обычного: пользователю нужно успеть скопировать код запроса. */
const ERROR_TOAST_MS = 10_000;

/** Toast неудавшегося действия: `detail` бэкенда и код запроса; `fallback` — для прочих исключений. */
export function showApiError(error: unknown, fallback: string): void {
  if (!isApiError(error)) {
    toast.error(fallback);
    return;
  }
  toast.error(error.detail, {
    description: <RequestCode requestId={error.requestId} />,
    duration: ERROR_TOAST_MS,
  });
}
