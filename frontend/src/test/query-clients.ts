// Отдельный модуль без импортов приложения: его подключает setup, а всё, что импортировано из setup,
// тест уже не сможет подменить через `vi.mock`.
import type { QueryClient } from '@tanstack/react-query';

const clients = new Set<QueryClient>();

export function trackQueryClient(client: QueryClient): QueryClient {
  clients.add(client);
  return client;
}

/** Снимает таймеры и кэш клиентов, созданных за тест. */
export function clearQueryClients(): void {
  for (const client of clients) {
    client.clear();
  }
  clients.clear();
}
