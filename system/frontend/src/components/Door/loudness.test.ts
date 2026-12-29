import { describe, expect, it } from 'vitest';
import { loudness, VOICE } from './loudness.ts';

/** Measures a constant sound with samples in [-1, 1]. */
function measure(sample: number): number {
  const analyser = {
    fftSize: 64,
    getFloatTimeDomainData: (samples: Float32Array) => samples.fill(sample),
  } as unknown as AnalyserNode;
  return loudness(analyser)();
}

describe('loudness', () => {
  it('is 0 in the silence and 1 for the loudest sound', () => {
    expect(measure(0)).toBe(0);
    expect(measure(1)).toBe(1);
  });

  it('grows with the sound', () => {
    expect(measure(0.05)).toBeGreaterThan(measure(0.01));
  });

  it('tells a voice from the noise of a quiet room', () => {
    expect(measure(0.003)).toBeLessThan(VOICE);
    expect(measure(0.05)).toBeGreaterThan(VOICE);
  });
});
