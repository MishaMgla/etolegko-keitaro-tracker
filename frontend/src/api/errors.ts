import type { ErrorField, ErrorResponse } from './types';

export interface ApiErrorInit {
  /** HTTP-статус; 0 — ответ не получен. */
  status: number;
  code: ErrorResponse['code'];
  detail: ErrorResponse['detail'];
  requestId: ErrorResponse['request_id'];
  errors?: ErrorField[];
  context?: ErrorResponse['context'];
  cause?: unknown;
}

/** Любой неуспешный запрос к бэкенду в формате из `03-backend-api.md`. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: string;
  readonly requestId: string;
  readonly errors: ErrorField[];
  readonly context: ErrorResponse['context'];

  constructor({ status, code, detail, requestId, errors = [], context = {}, cause }: ApiErrorInit) {
    super(detail, { cause });
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.requestId = requestId;
    this.errors = errors;
    this.context = context;
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}
