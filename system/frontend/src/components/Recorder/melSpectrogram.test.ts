import { describe, expect, it } from 'vitest';
import { createMelFilterbank, hertzToMel, melBandDecibels, melToHertz } from './melSpectrogram.ts';

const options = { binCount: 1024, sampleRate: 48000, bandCount: 64, maxFrequency: 8000 };

describe('Mel scale', () => {
  it('maps 1000 Hz to about 1000 mel and back', () => {
    expect(hertzToMel(1000)).toBeCloseTo(1000, 0);
    expect(melToHertz(hertzToMel(3456))).toBeCloseTo(3456, 6);
  });
});

describe('createMelFilterbank', () => {
  it('builds one non-empty filter per band, in increasing frequency', () => {
    const filters = createMelFilterbank(options);
    expect(filters).toHaveLength(64);
    filters.forEach((filter) => {
      expect(filter.weights.some((weight) => weight > 0)).toBe(true);
      filter.weights.forEach((weight) => {
        expect(weight).toBeGreaterThanOrEqual(0);
        expect(weight).toBeLessThanOrEqual(1);
      });
    });
    const starts = filters.map((filter) => filter.firstBin);
    expect(starts).toEqual([...starts].sort((a, b) => a - b));
  });

  it('never goes past the maximum frequency', () => {
    const binWidth = options.sampleRate / 2 / options.binCount;
    const last = createMelFilterbank(options).at(-1);
    const lastBin = (last?.firstBin ?? 0) + (last?.weights.length ?? 0) - 1;
    expect(lastBin * binWidth).toBeLessThanOrEqual(options.maxFrequency + binWidth);
  });

  it('caps the maximum frequency at the Nyquist frequency', () => {
    const filters = createMelFilterbank({ ...options, sampleRate: 8000 });
    const last = filters.at(-1);
    expect((last?.firstBin ?? 0) + (last?.weights.length ?? 0)).toBeLessThanOrEqual(1024);
  });
});

describe('melBandDecibels', () => {
  const filters = createMelFilterbank(options);

  it('gives the level of a flat spectrum in every band', () => {
    const levels = melBandDecibels(new Float32Array(1024).fill(0.01), filters);
    expect(levels).toHaveLength(64);
    levels.forEach((level) => expect(level).toBeCloseTo(-20, 4));
  });

  it('gives no level at all without any sound', () => {
    expect(melBandDecibels(new Float32Array(1024), filters)).toEqual(
      new Array<number>(64).fill(-Infinity),
    );
  });

  it('lights only the bands around a pure tone', () => {
    const power = new Float32Array(1024);
    power[Math.round(1000 / (options.sampleRate / 2 / options.binCount))] = 1;
    const lit = melBandDecibels(power, filters).filter((level) => level > -Infinity);
    expect(lit.length).toBeGreaterThan(0);
    expect(lit.length).toBeLessThanOrEqual(2);
  });
});
