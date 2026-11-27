// Заглушка с итоговыми сигнатурами: отправку ошибок фронта на бэкенд реализует W1-11
// (docs/implementation/07-observability.md, раздел «Фронтенд»).
import type { ClientLogEntry } from '@/api/types';

/** Что сообщает вызывающий код; `url`, `user_agent` и `count` заполняет сам логгер. */
export type LogReport = Pick<ClientLogEntry, 'message'> &
  Partial<Pick<ClientLogEntry, 'level' | 'stack' | 'request_id' | 'context'>>;

/** Подписывает логгер на глобальные ошибки. Вызывается в `main.tsx` до рендера. */
export function initLogger(): void {}

/** Ставит ошибку в очередь отправки. Никогда не бросает. */
export function report(entry: LogReport): void {
  void entry;
}
