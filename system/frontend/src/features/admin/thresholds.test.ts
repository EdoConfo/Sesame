import { describe, expect, it } from 'vitest';
import { thresholdsToInputs, validateThresholds } from './thresholds.ts';

describe('validateThresholds', () => {
  it('parses valid values', () => {
    expect(
      validateThresholds({ t_low: '0.3', t_high: ' 0.75 ', t_final: '0.6', t_voice: '0.5' }),
    ).toEqual({
      ok: true,
      thresholds: { t_low: 0.3, t_high: 0.75, t_final: 0.6, t_voice: 0.5 },
    });
  });

  it('accepts equal step-up thresholds', () => {
    const inputs = { t_low: '0.5', t_high: '0.5', t_final: '0.5', t_voice: '0.5' };
    expect(validateThresholds(inputs).ok).toBe(true);
  });

  it.each([
    { t_low: '', t_high: '0.7', t_final: '0.55', t_voice: '0.5' },
    { t_low: '0.3', t_high: 'abc', t_final: '0.55', t_voice: '0.5' },
    { t_low: '0.3', t_high: '0.7', t_final: 'Infinity', t_voice: '0.5' },
    { t_low: '0.3', t_high: '0.7', t_final: '0.55', t_voice: '' },
  ])('asks for a number in every field: %o', (inputs) => {
    expect(validateThresholds(inputs)).toEqual({ ok: false, error: 'admin.thresholds.required' });
  });

  it('refuses t_low above t_high', () => {
    const inputs = { t_low: '0.8', t_high: '0.7', t_final: '0.55', t_voice: '0.5' };
    expect(validateThresholds(inputs)).toEqual({
      ok: false,
      error: 'admin.thresholds.lowAboveHigh',
    });
  });

  it.each(['-0.1', '0', '1.1'])('refuses t_voice outside (0, 1]: %s', (tVoice) => {
    const inputs = { t_low: '0.3', t_high: '0.7', t_final: '0.55', t_voice: tVoice };
    expect(validateThresholds(inputs)).toEqual({
      ok: false,
      error: 'admin.thresholds.voiceOutOfRange',
    });
  });

  it.each(['0.01', '1'])('accepts t_voice above 0 and up to 1: %s', (tVoice) => {
    const inputs = { t_low: '0.3', t_high: '0.7', t_final: '0.55', t_voice: tVoice };
    expect(validateThresholds(inputs).ok).toBe(true);
  });
});

describe('thresholdsToInputs', () => {
  it('round-trips through validation', () => {
    const thresholds = { t_low: 0.35, t_high: 0.7, t_final: 0.55, t_voice: 0.5 };
    expect(validateThresholds(thresholdsToInputs(thresholds))).toEqual({ ok: true, thresholds });
  });
});
