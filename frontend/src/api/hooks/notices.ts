import { toast } from 'sonner';

import type { Notice } from '../types';

/** Показывает уведомления из ответа мутации; предупреждения — жёлтые. */
export function showNotices(notices: Notice[]): void {
  for (const notice of notices) {
    const show = notice.level === 'warning' ? toast.warning : toast.info;
    show(notice.text);
  }
}
