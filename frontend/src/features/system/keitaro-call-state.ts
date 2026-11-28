import type { LastKeitaroCall } from '@/api/types';

import type { Tone } from './tone';

export interface KeitaroCallState {
  tone: Tone;
  label: string;
}

/**
 * Итог последнего вызова Keitaro: зелёный — успех, жёлтый — 4xx, красный — 5xx, сеть
 * или непригодный ответ, серый — вызовов не было.
 */
export function keitaroCallState(call: LastKeitaroCall | null): KeitaroCallState {
  if (!call) {
    return { tone: 'neutral', label: 'Вызовов не было' };
  }
  const { status, error } = call;
  if (status === null) {
    return { tone: 'danger', label: 'Нет ответа' };
  }
  if (status >= 500) {
    return { tone: 'danger', label: 'Ошибка сервера' };
  }
  if (status >= 400) {
    return { tone: 'warning', label: 'Запрос отклонён' };
  }
  // Ответ с «хорошим» статусом тоже может оказаться непригодным — тогда бэкенд заполняет `error`.
  if (error !== null) {
    return { tone: 'danger', label: 'Непригодный ответ' };
  }
  return { tone: 'success', label: 'Успешно' };
}
