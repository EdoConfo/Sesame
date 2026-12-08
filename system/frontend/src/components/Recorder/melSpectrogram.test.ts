import { describe, expect, it, vi } from 'vitest';
import {
  createMelFilterbank,
  drawSpectrogramColumn,
  hertzToMel,
  levelColour,
  melBandLevels,
  melToHertz,
} from './melSpectrogram.ts';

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

describe('melBandLevels', () => {
  const filters = createMelFilterbank(options);

  it('gives 0 for silence and 1 for the loudest level', () => {
    expect(melBandLevels(new Float32Array(1024).fill(-100), filters, -100, -30)).toEqual(
      new Array<number>(64).fill(0),
    );
    expect(melBandLevels(new Float32Array(1024).fill(-30), filters, -100, -30)).toEqual(
      new Array<number>(64).fill(1),
    );
  });

  it('lights only the bands around a pure tone', () => {
    const spectrum = new Float32Array(1024).fill(-Infinity);
    const toneBin = Math.round(1000 / (options.sampleRate / 2 / options.binCount));
    spectrum[toneBin] = -40;
    const levels = melBandLevels(spectrum, filters, -100, -30);
    const lit = levels.flatMap((level, band) => (level > 0 ? [band] : []));
    expect(lit.length).toBeGreaterThan(0);
    expect(lit.length).toBeLessThanOrEqual(2);
  });
});

describe('drawing', () => {
  it('uses darker colours for quieter levels', () => {
    expect(levelColour(0)).not.toBe(levelColour(1));
  });

  it('scrolls left and draws one cell per band on the right edge', () => {
    const fillRect = vi.fn();
    const drawImage = vi.fn();
    const canvas = { width: 300, height: 128 };
    const context = {
      canvas,
      fillRect,
      drawImage,
      fillStyle: '',
    } as unknown as CanvasRenderingContext2D;

    drawSpectrogramColumn(context, [0, 0.5, 1, 1]);

    expect(drawImage).toHaveBeenCalledWith(canvas, -1, 0);
    expect(fillRect).toHaveBeenCalledTimes(4);
    expect(fillRect).toHaveBeenNthCalledWith(1, 299, 96, 1, 32);
    expect(fillRect).toHaveBeenNthCalledWith(4, 299, 0, 1, 32);
  });
});
