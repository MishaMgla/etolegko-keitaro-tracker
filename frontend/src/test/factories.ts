// Фабрики ответов API. Типы — из сгенерированной схемы, поэтому изменение контракта ломает `tsc`.
// Импортируются только типы: модуль подключается из setup.
import type {
  CampaignCreated,
  CampaignList,
  CampaignListItem,
  CampaignView,
  CatalogResponse,
  ErrorEventItem,
  ErrorResponse,
  ErrorsPage,
  EventsPage,
  FetchResponse,
  HealthResponse,
  Notice,
  OfferItem,
  OfferRow,
  OfferRowChanged,
  OfferSearchResponse,
  OffersRefreshResponse,
  OffersStatus,
  ReadyResponse,
  StreamEventItem,
  StreamMutationResult,
  StreamView,
  SystemStatus,
} from '@/api/types';

export const TEST_TIME = '2026-11-27T12:00:00.000000Z';
export const TEST_REQUEST_ID = '0f8fad5b-d9cb-469f-a165-70867728950e';

export type OfferRowOverrides = Partial<Omit<OfferRow, 'changed'>> & { changed?: Partial<OfferRowChanged> };

export function makeOfferRow({ changed, ...overrides }: OfferRowOverrides = {}): OfferRow {
  const offerId = overrides.offer_id ?? 101;
  return {
    offer_id: offerId,
    name: `Оффер ${offerId}`,
    countries: ['AU'],
    in_catalog: true,
    status: 'active',
    share: 50,
    pinned: false,
    base_status: 'active',
    base_share: 50,
    base_pinned: false,
    ...overrides,
    changed: { membership: false, pin: false, share: false, ...changed },
  };
}

/** По умолчанию — офферный поток без изменений с двумя офферами 50/50. */
export function makeStreamView(overrides: Partial<StreamView> = {}): StreamView {
  return {
    id: 11,
    name: 'Офферы',
    position: 2,
    schema: 'landings',
    is_offer_stream: true,
    dirty: false,
    changes_count: 0,
    readonly_reason: null,
    normalize_pending: false,
    share_sum_invalid: false,
    active_share_sum: 100,
    push: null,
    last_push_error: null,
    shares_changed: false,
    offers: [makeOfferRow({ offer_id: 101 }), makeOfferRow({ offer_id: 102 })],
    ...overrides,
  };
}

/** По умолчанию — синхронизированная кампания: не офферный поток (10) и офферный (11). */
export function makeCampaignView(overrides: Partial<CampaignView> = {}): CampaignView {
  return {
    id: 1,
    name: 'Тестовая кампания',
    alias: 'test-alias',
    url: 'https://keitaro.test/test-alias',
    created_via_wrapper: true,
    synced: true,
    deleted_in_keitaro: false,
    fetched_at: TEST_TIME,
    streams: [
      makeStreamView({
        id: 10,
        name: 'Гео-фильтр',
        position: 1,
        schema: 'redirect',
        is_offer_stream: false,
        active_share_sum: 0,
        offers: [],
      }),
      makeStreamView(),
    ],
    ...overrides,
  };
}

export function makeNotice(overrides: Partial<Notice> = {}): Notice {
  return { level: 'info', code: 'test_notice', text: 'Уведомление', ...overrides };
}

export function makeApiErrorBody(overrides: Partial<ErrorResponse> = {}): ErrorResponse {
  return {
    detail: 'Ошибка запроса',
    code: 'validation_error',
    request_id: TEST_REQUEST_ID,
    errors: [],
    context: {},
    ...overrides,
  };
}

export function makeStreamMutationResult(
  overrides: Partial<StreamMutationResult> = {},
): StreamMutationResult {
  return { stream: makeStreamView(), notices: [], ...overrides };
}

export function makeFetchResponse(overrides: Partial<FetchResponse> = {}): FetchResponse {
  return { campaign: makeCampaignView(), notices: [], ...overrides };
}

export function makeCampaignCreated(overrides: Partial<CampaignCreated> = {}): CampaignCreated {
  const campaign = overrides.campaign ?? makeCampaignView();
  return { campaign, url: campaign.url ?? 'https://keitaro.test/test-alias', ...overrides };
}

export function makeCampaignListItem(overrides: Partial<CampaignListItem> = {}): CampaignListItem {
  return {
    id: 1,
    name: 'Тестовая кампания',
    alias: 'test-alias',
    url: 'https://keitaro.test/test-alias',
    created_via_wrapper: true,
    synced: true,
    deleted_in_keitaro: false,
    ...overrides,
  };
}

export function makeCampaignList(overrides: Partial<CampaignList> = {}): CampaignList {
  return { items: [makeCampaignListItem()], listed_at: TEST_TIME, stale: false, ...overrides };
}

export function makeOfferItem(overrides: Partial<OfferItem> = {}): OfferItem {
  const id = overrides.id ?? 103;
  return { id, name: `Оффер ${id}`, countries: ['AU'], ...overrides };
}

export function makeOfferSearchResponse(overrides: Partial<OfferSearchResponse> = {}): OfferSearchResponse {
  return { items: [makeOfferItem()], synced_at: TEST_TIME, ...overrides };
}

export function makeOffersStatus(overrides: Partial<OffersStatus> = {}): OffersStatus {
  return { count: 3, synced_at: TEST_TIME, last_error: null, ...overrides };
}

export function makeOffersRefreshResponse(
  overrides: Partial<OffersRefreshResponse> = {},
): OffersRefreshResponse {
  return { count: 3, synced_at: TEST_TIME, ...overrides };
}

export function makeCatalog(overrides: Partial<CatalogResponse> = {}): CatalogResponse {
  return {
    domains: [{ id: 1, name: 'keitaro.test' }],
    groups: [{ id: 2, name: 'Основная группа' }],
    traffic_sources: [{ id: 3, name: 'Основной источник' }],
    defaults: { domain_id: 1, group_id: 2, traffic_source_id: 3 },
    ...overrides,
  };
}

export function makeStreamEvent(overrides: Partial<StreamEventItem> = {}): StreamEventItem {
  return {
    id: 1,
    kind: 'add',
    scope: 'draft',
    offer_id: 103,
    shares_before: { '101': 50, '102': 50 },
    shares_after: { '101': 34, '102': 33, '103': 33 },
    details: null,
    request_id: TEST_REQUEST_ID,
    created_at: TEST_TIME,
    ...overrides,
  };
}

export function makeEventsPage(overrides: Partial<EventsPage> = {}): EventsPage {
  return { items: [makeStreamEvent()], next_cursor: null, ...overrides };
}

export function makeSystemStatus(overrides: Partial<SystemStatus> = {}): SystemStatus {
  return {
    version: '0.1.0',
    profile: 'fake',
    keitaro_base_url: 'http://localhost:8090',
    db: 'ok',
    migration_revision: '0001',
    last_keitaro_call: null,
    errors_24h: { backend: 0, frontend: 0 },
    ...overrides,
  };
}

export function makeErrorEvent(overrides: Partial<ErrorEventItem> = {}): ErrorEventItem {
  return {
    id: 1,
    source: 'backend',
    level: 'error',
    message: 'Тестовая ошибка',
    stack: null,
    count: 1,
    request_id: TEST_REQUEST_ID,
    path: '/api/campaigns',
    user_agent: null,
    context: null,
    created_at: TEST_TIME,
    ...overrides,
  };
}

export function makeErrorsPage(overrides: Partial<ErrorsPage> = {}): ErrorsPage {
  return { items: [makeErrorEvent()], next_cursor: null, ...overrides };
}

export function makeHealthResponse(overrides: Partial<HealthResponse> = {}): HealthResponse {
  return { status: 'ok', ...overrides };
}

export function makeReadyResponse(overrides: Partial<ReadyResponse> = {}): ReadyResponse {
  return { db: 'ok', migrations: 'head', last_keitaro_call: null, ...overrides };
}
