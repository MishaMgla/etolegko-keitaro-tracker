import type { APIRequestContext } from '@playwright/test';

const fakeURL = process.env.E2E_FAKE_URL || 'http://127.0.0.1:18090';

type Fault = {
  mode: 'timeout_before' | 'timeout_after_apply' | 'delayed_apply' | 'close_connection' | 'status_500' | 'status_502' | 'status_500_after_apply' | 'status_406_offer';
  method?: string;
  path?: string;
  times?: number;
  delay_seconds?: number;
  apply_after_seconds?: number;
};
type Offer = { offer_id: number; share: number; state?: 'active' | 'disabled' };

export function createFake(request: APIRequestContext) {
  async function send(method: 'GET' | 'POST' | 'PUT' | 'DELETE', path: string, data?: unknown) {
    const response = await request.fetch(`${fakeURL}${path}`, {
      method, data, headers: { 'Api-Key': 'fake-local-key' },
    });
    if (!response.ok()) throw new Error(`fake ${method} ${path}: ${response.status()} ${await response.text()}`);
    return response.json();
  }
  return {
    reset: () => send('POST', '/__fake__/reset'),
    state: () => send('GET', '/__fake__/state'),
    seed: (scenario: 'video') => send('POST', '/__fake__/seed', { scenario }),
    faults: {
      add: (fault: Fault) => send('POST', '/__fake__/faults', fault),
      clear: () => send('DELETE', '/__fake__/faults'),
    },
    calls: () => send('GET', '/__fake__/calls'),
    putStreamOffers: (streamId: number, offers: Offer[]) =>
      send('PUT', `/admin_api/v1/streams/${streamId}`, { offers }),
  };
}
