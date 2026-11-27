import { describe, expect, it } from 'vitest';

import { formatDateTime, formatShareChange, shortRequestId } from './format';

describe('formatShareChange', () => {
  it('показывает старую и новую долю', () => {
    expect(formatShareChange(33, 25)).toBe('33 → 25');
  });

  it('без изменения показывает одно число', () => {
    expect(formatShareChange(25, 25)).toBe('25');
  });

  it('не теряет нулевую долю', () => {
    expect(formatShareChange(0, 50)).toBe('0 → 50');
    expect(formatShareChange(50, 0)).toBe('50 → 0');
  });
});

describe('formatDateTime', () => {
  it('форматирует момент в местном времени по-русски', () => {
    // Дата без часового пояса читается как местная, поэтому тест не зависит от TZ машины.
    expect(formatDateTime('2026-11-27T14:05:09')).toBe('27.11.2026, 14:05:09');
  });

  it.each([null, undefined, '', 'не дата'])('для %j показывает прочерк', (value) => {
    expect(formatDateTime(value)).toBe('—');
  });
});

describe('shortRequestId', () => {
  it('берёт первые 8 символов', () => {
    expect(shortRequestId('0f8fad5b-d9cb-469f-a165-70867728950e')).toBe('0f8fad5b');
  });
});
