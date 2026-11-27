// Короткие имена для моделей из сгенерированной схемы. Своих копий моделей не заводим.
import type { components, operations, paths } from './schema';

export type { components, operations, paths };

type Schemas = components['schemas'];

// Общее
export type ErrorResponse = Schemas['ErrorResponse'];
export type ErrorField = Schemas['ErrorField'];
export type Notice = Schemas['Notice'];

// Каталог
export type OfferItem = Schemas['OfferItem'];
export type OfferSearchResponse = Schemas['OfferSearchResponse'];
export type OffersStatus = Schemas['OffersStatus'];
export type OffersRefreshResponse = Schemas['OffersRefreshResponse'];
export type CatalogItem = Schemas['CatalogItem'];
export type CatalogDefaults = Schemas['CatalogDefaults'];
export type CatalogResponse = Schemas['CatalogResponse'];

// Кампании
export type CreateCampaignIn = Schemas['CreateCampaignIn'];
export type CampaignCreated = Schemas['CampaignCreated'];
export type CampaignList = Schemas['CampaignList'];
export type CampaignListItem = Schemas['CampaignListItem'];
export type CampaignView = Schemas['CampaignView'];
export type FetchResponse = Schemas['FetchResponse'];
export type CampaignsRefresh = NonNullable<
  NonNullable<operations['list_campaigns_api_campaigns_get']['parameters']['query']>['refresh']
>;

// Потоки
export type StreamView = Schemas['StreamView'];
export type StreamPushState = Schemas['StreamPushState'];
export type LastPushError = Schemas['LastPushError'];
export type ReadonlyReason = NonNullable<StreamView['readonly_reason']>;
export type OfferRow = Schemas['OfferRow'];
export type OfferRowChanged = Schemas['OfferRowChanged'];
export type OfferStatus = OfferRow['status'];
export type StreamOfferRequest = Schemas['StreamOfferRequest'];
export type PushRequest = Schemas['PushRequest'];
export type StreamMutationResult = Schemas['StreamMutationResult'];
export type StreamEventItem = Schemas['StreamEventItem'];
export type EventsPage = Schemas['EventsPage'];

// Система
export type HealthResponse = Schemas['HealthResponse'];
export type ReadyResponse = Schemas['ReadyResponse'];
export type SystemStatus = Schemas['SystemStatus'];
export type LastKeitaroCall = Schemas['LastKeitaroCall'];
export type ErrorCounts = Schemas['ErrorCounts'];
export type ErrorEventItem = Schemas['ErrorEventItem'];
export type ErrorSource = ErrorEventItem['source'];
export type ErrorsPage = Schemas['ErrorsPage'];
export type ClientLogEntry = Schemas['ClientLogEntry'];
export type ClientLogsRequest = Schemas['ClientLogsRequest'];
