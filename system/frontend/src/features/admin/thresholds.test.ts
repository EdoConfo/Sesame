import { describe, expect, it } from 'vitest';
import { thresholdsToInputs, validateThresholds } from './thresholds.ts';

describe('validateThresholds', () => {
  it('parses valid values', () => {
    expect(validateThresholds({ t_low: '0.3', t_high: ' 0.75 ', t_final: '0.6' })).toEqual({
      ok: true,
      thresholds: { t_low: 0.3, t_high: 0.75, t_final: 0.6 },
    });
  });

  it('accepts equal step-up thresholds', () => {
    expect(validateThresholds({ t_low: '0.5', t_high: '0.5', t_final: '0.5' }).ok).toBe(true);
  });

  it.each([
    { t_low: '', t_high: '0.7', t_final: '0.55' },
    { t_low: '0.3', t_high: 'abc', t_final: '0.55' },
    { t_low: '0.3', t_high: '0.7', t_final: 'Infinity' },
  ])('asks for a number in every field: %o', (inputs) => {
    expect(validateThresholds(inputs)).toEqual({ ok: false, error: 'admin.thresholds.required' });
  });

  it('refuses t_low above t_high', () => {
    expect(validateThresholds({ t_low: '0.8', t_high: '0.7', t_final: '0.55' })).toEqual({
      ok: false,
      error: 'admin.thresholds.lowAboveHigh',
    });
  });
});

describe('thresholdsToInputs', () => {
  it('round-trips through validation', () => {
    const thresholds = { t_low: 0.35, t_high: 0.7, t_final: 0.55 };
    expect(validateThresholds(thresholdsToInputs(thresholds))).toEqual({ ok: true, thresholds });
  });
});
