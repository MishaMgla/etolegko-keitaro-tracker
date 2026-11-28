import * as Sentry from '@sentry/react';

import { lastRequestId } from '@/api/client';

/** Инициализирует Sentry. Вызывается в `main.tsx` до рендера. */
export function initSentry(): void {
  const dsn = import.meta.env.VITE_SENTRY_DSN;
  if (!dsn) return;

  Sentry.init({
    dsn,
    beforeSend(event) {
      if (event.request?.url) {
        event.request.url = event.request.url.replace(/\?[^#]*/, '');
      }
      const requestId = lastRequestId();
      if (requestId) event.tags = { ...event.tags, request_id: requestId };
      return event;
    },
  });
}
