import { report } from '@/lib/logger';
import { newRequestId } from '@/lib/request-id';

import { ApiError } from './errors';
import type { ErrorResponse } from './types';

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

const REQUEST_ID_HEADER = 'X-Request-ID';

let latestRequestId: string | null = null;

/** `request_id` последнего отправленного запроса — для экрана ошибки. */
export function lastRequestId(): string | null {
  return latestRequestId;
}

/**
 * Запрос к бэкенду: JSON туда и обратно, свой `X-Request-ID` у каждого вызова.
 * Любая неудача — `ApiError`; пустой ответ (204, 202 без тела) — `undefined`.
 */
export async function request<T>(method: HttpMethod, path: string, body?: unknown): Promise<T> {
  const requestId = newRequestId();
  latestRequestId = requestId;

  const headers: Record<string, string> = { Accept: 'application/json', [REQUEST_ID_HEADER]: requestId };
  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
  }

  let response: Response;
  let text: string;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    text = await response.text();
  } catch (cause) {
    throw reported(
      new ApiError({
        status: 0,
        code: 'network_error',
        detail: 'Нет связи с сервером. Проверьте сеть и повторите.',
        requestId,
        cause,
      }),
      method,
      path,
    );
  }

  const payload = parseJson(text);

  if (!response.ok) {
    throw reported(toApiError(response, payload, requestId), method, path);
  }
  if (text === '') {
    return undefined as T;
  }
  if (payload === undefined) {
    throw reported(
      new ApiError({
        status: response.status,
        code: 'invalid_response',
        detail: 'Сервер прислал ответ, который не удалось разобрать.',
        requestId: response.headers.get(REQUEST_ID_HEADER) ?? requestId,
      }),
      method,
      path,
    );
  }
  return payload as T;
}

function parseJson(text: string): unknown {
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return undefined;
  }
}

function isErrorResponse(
  payload: unknown,
): payload is Partial<ErrorResponse> & { detail: string; code: string } {
  return (
    typeof payload === 'object' &&
    payload !== null &&
    'detail' in payload &&
    typeof payload.detail === 'string' &&
    'code' in payload &&
    typeof payload.code === 'string'
  );
}

function toApiError(response: Response, payload: unknown, requestId: string): ApiError {
  const { status } = response;
  const serverRequestId = response.headers.get(REQUEST_ID_HEADER) ?? requestId;

  if (isErrorResponse(payload)) {
    return new ApiError({
      status,
      code: payload.code,
      detail: payload.detail,
      requestId: payload.request_id || serverRequestId,
      errors: payload.errors,
      context: payload.context,
    });
  }
  // Ответил не бэкенд (прокси, шлюз) или формат нарушен.
  return new ApiError({
    status,
    code: 'http_error',
    detail: `Сервер ответил ошибкой ${status}.`,
    requestId: serverRequestId,
  });
}

/** Сбои сервера и сети уходят в логгер; ожидаемые 4xx — нет. */
function reported(error: ApiError, method: HttpMethod, path: string): ApiError {
  if (error.status === 0 || error.status >= 500) {
    // Строка запроса не нужна для разбора и может содержать ввод пользователя.
    const [pathname] = path.split('?');
    report({
      level: 'error',
      message: `ApiError ${error.status} ${error.code}: ${method} ${pathname}`,
      stack: error.stack,
      request_id: error.requestId,
      context: { status: error.status, code: error.code, method, path: pathname },
    });
  }
  return error;
}
