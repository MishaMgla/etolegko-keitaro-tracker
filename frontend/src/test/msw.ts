// Мок бэкенда: обработчики по умолчанию на каждый эндпоинт `03-backend-api.md`.
// Переопределить ответ в тесте — `server.use(...)` или `failWith(...)`; setup сбрасывает это после теста.
import { http, HttpResponse, matchRequestUrl, type PathParams } from 'msw';
import { setupServer } from 'msw/node';

import type { HttpMethod } from '@/api/client';
import type { CreateCampaignIn, ErrorResponse } from '@/api/types';

import {
  makeApiErrorBody,
  makeCampaignCreated,
  makeCampaignList,
  makeCampaignView,
  makeCatalog,
  makeErrorsPage,
  makeEventsPage,
  makeFetchResponse,
  makeHealthResponse,
  makeOfferSearchResponse,
  makeOffersRefreshResponse,
  makeOffersStatus,
  makeReadyResponse,
  makeStreamMutationResult,
  makeStreamView,
  makeSystemStatus,
} from './factories';

function campaignId(params: PathParams): number {
  return Number(params.id);
}

/** Ответ мутации потока: поток с тем же `id`, что в адресе. */
function streamResult({ params }: { params: PathParams }) {
  return HttpResponse.json(makeStreamMutationResult({ stream: makeStreamView({ id: Number(params.id) }) }));
}

export const handlers = [
  http.get('/health', () => HttpResponse.json(makeHealthResponse())),
  http.get('/health/ready', () => HttpResponse.json(makeReadyResponse())),
  http.get('/metrics', () => HttpResponse.text('# TYPE up gauge\nup 1\n')),

  http.get('/api/offers', () => HttpResponse.json(makeOfferSearchResponse())),
  http.get('/api/offers/status', () => HttpResponse.json(makeOffersStatus())),
  http.post('/api/offers/refresh', () => HttpResponse.json(makeOffersRefreshResponse())),
  http.get('/api/catalog', () => HttpResponse.json(makeCatalog())),

  http.get('/api/campaigns', () => HttpResponse.json(makeCampaignList())),
  http.post('/api/campaigns', async ({ request }) => {
    const { name } = (await request.json()) as CreateCampaignIn;
    return HttpResponse.json(makeCampaignCreated({ campaign: makeCampaignView({ name }) }), {
      status: 201,
    });
  }),
  http.get('/api/campaigns/:id', ({ params }) =>
    HttpResponse.json(makeCampaignView({ id: campaignId(params) })),
  ),
  http.post('/api/campaigns/:id/fetch', ({ params }) =>
    HttpResponse.json(makeFetchResponse({ campaign: makeCampaignView({ id: campaignId(params) }) })),
  ),

  http.post('/api/streams/:id/offers', streamResult),
  http.post('/api/streams/:id/offers/:offerId/remove', streamResult),
  http.post('/api/streams/:id/offers/:offerId/restore', streamResult),
  http.post('/api/streams/:id/offers/:offerId/pin', streamResult),
  http.post('/api/streams/:id/offers/:offerId/unpin', streamResult),
  http.post('/api/streams/:id/normalize', streamResult),
  http.post('/api/streams/:id/cancel', streamResult),
  http.post('/api/streams/:id/push', streamResult),
  http.post('/api/streams/:id/push/recheck', streamResult),
  http.get('/api/streams/:id/events', () => HttpResponse.json(makeEventsPage())),

  http.get('/api/system/status', () => HttpResponse.json(makeSystemStatus())),
  http.get('/api/system/errors', () => HttpResponse.json(makeErrorsPage())),
  http.post('/api/client-logs', () => new HttpResponse(null, { status: 202 })),
];

export const server = setupServer(...handlers);

let calls: { method: string; url: URL }[] = [];

server.events.on('request:start', ({ request }) => {
  calls.push({ method: request.method, url: new URL(request.url) });
});

/** Забывает накопленные вызовы; setup делает это после каждого теста. */
export function resetCalls(): void {
  calls = [];
}

/**
 * Сколько раз вызван эндпоинт с начала теста. Путь — конкретный (`/api/campaigns/1`)
 * или шаблон (`/api/campaigns/:id`); строка запроса не учитывается.
 */
export function callsTo(method: HttpMethod, path: string): number {
  return calls.filter(
    (call) => call.method === method && matchRequestUrl(call.url, path, window.location.origin).matches,
  ).length;
}

/**
 * Заставляет эндпоинт отвечать ошибкой в формате бэкенда до конца теста.
 * `status` 0 — сетевая ошибка (ответа нет, `code` не используется).
 */
export function failWith(
  method: HttpMethod,
  path: string,
  status: number,
  code: string,
  body: Partial<ErrorResponse> = {},
): void {
  const register = http[method.toLowerCase() as Lowercase<HttpMethod>];
  server.use(
    register(path, ({ request }) => {
      if (status === 0) {
        return HttpResponse.error();
      }
      // Как бэкенд: возвращаем `request_id` запроса.
      const requestId = request.headers.get('X-Request-ID') ?? undefined;
      return HttpResponse.json(
        makeApiErrorBody({ code, ...(requestId && { request_id: requestId }), ...body }),
        { status },
      );
    }),
  );
}
