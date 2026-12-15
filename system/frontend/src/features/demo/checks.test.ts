import { describe, expect, it } from 'vitest';
import { checkResults, type DemoDetails } from './checks.ts';

const passing: DemoDetails = {
  answers_asked: 2,
  answers_ok: 2,
  digits_ok: true,
  duress: false,
  fused: 0.88,
  spoof: 0.04,
  spoof_threshold: 0.5,
  stress: 0.21,
  stress_threshold: 0.5,
  t_final: 0.5,
  t_voice: 0.5,
  voice: 0.82,
};

describe('checkResults', () => {
  it('passes every check of a genuine access', () => {
    expect(checkResults(passing)).toEqual({
      voice: true,
      digits: true,
      spoof: true,
      stress: true,
      fused: true,
    });
  });

  it('fails each check on the wrong side of its threshold', () => {
    expect(
      checkResults({
        ...passing,
        voice: 0.49,
        digits_ok: false,
        spoof: 0.51,
        stress: 0.51,
        fused: 0.49,
      }),
    ).toEqual({ voice: false, digits: false, spoof: false, stress: false, fused: false });
  });

  it('passes a score equal to its threshold, as the backend decision does', () => {
    expect(checkResults({ ...passing, voice: 0.5, spoof: 0.5, stress: 0.5, fused: 0.5 })).toEqual({
      voice: true,
      digits: true,
      spoof: true,
      stress: true,
      fused: true,
    });
  });
});
