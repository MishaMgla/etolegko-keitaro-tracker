import { describe, expect, it } from 'vitest';

import backendSource from '../../../backend/app/countries.py?raw';

import { COUNTRIES, countryName } from './countries';

describe('countries', () => {
  it('содержит 249 уникальных кодов из двух заглавных букв', () => {
    const codes = COUNTRIES.map((country) => country.code);

    expect(codes).toHaveLength(249);
    expect(new Set(codes).size).toBe(249);
    expect(codes.every((code) => /^[A-Z]{2}$/.test(code))).toBe(true);
  });

  it('называет страны по-русски', () => {
    expect(COUNTRIES).toContainEqual({ code: 'AU', name: 'Австралия' });
    expect(countryName('AU')).toBe('Австралия');
  });

  it('возвращает неизвестный код как есть', () => {
    expect(countryName('ZZ')).toBe('ZZ');
    expect(countryName('toString')).toBe('toString');
  });

  it('совпадает со списком бэкенда', () => {
    const backend = [...backendSource.matchAll(/^ {4}"([A-Z]{2})": "(.+)",$/gm)].map(([, code, name]) => ({
      code,
      name,
    }));

    expect(COUNTRIES).toEqual(backend);
  });
});
