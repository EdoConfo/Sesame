import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { clipSpectrogram, computeSpectrogram, EmptyClipError } from './clipSpectrogram.ts';

const sampleRate = 16_000;

/** A pure tone, at 16 kHz. */
function tone(frequency: number, seconds: number, amplitude = 0.5): Float32Array {
  return Float32Array.from(
    { length: seconds * sampleRate },
    (_, index) => amplitude * Math.sin((2 * Math.PI * frequency * index) / sampleRate),
  );
}

/** Computes a spectrogram that nobody stops. */
function compute(samples: Float32Array) {
  return computeSpectrogram(samples, new AbortController().signal);
}

/** Index of the loudest band of a column. */
function loudestBand(column: readonly number[] = []): number {
  return column.indexOf(Math.max(...column));
}

beforeEach(() => {
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => setTimeout(callback, 0));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('computeSpectrogram', () => {
  it('gives one column every 10 ms, with levels in [0, 1]', async () => {
    const { seconds, columns } = await compute(tone(440, 1));
    expect(seconds).toBe(1);
    expect(columns).toHaveLength(100);
    columns.flat().forEach((level) => {
      expect(level).toBeGreaterThanOrEqual(0);
      expect(level).toBeLessThanOrEqual(1);
    });
  });

  it('shows a higher tone in a higher band', async () => {
    const low = await compute(tone(300, 0.5));
    const high = await compute(tone(3000, 0.5));
    expect(loudestBand(high.columns[20])).toBeGreaterThan(loudestBand(low.columns[20]));
  });

  it('shows when the sound starts', async () => {
    const samples = new Float32Array(sampleRate);
    samples.set(tone(440, 0.5), sampleRate / 2);
    const { columns } = await compute(samples);
    expect(Math.max(...(columns[20] ?? []))).toBe(0);
    expect(Math.max(...(columns[80] ?? []))).toBeGreaterThan(0.9);
  });

  it('shows a soft voice as well as a loud one', async () => {
    const loud = await compute(tone(440, 0.5, 0.5));
    const soft = await compute(tone(440, 0.5, 0.005));
    expect(soft.columns[20]?.[10]).toBeCloseTo(loud.columns[20]?.[10] ?? 0, 3);
  });

  it('has a limited number of columns for a long clip', async () => {
    const { seconds, columns } = await compute(new Float32Array(30 * sampleRate));
    expect(seconds).toBe(30);
    expect(columns).toHaveLength(480);
    expect(columns.flat().every((level) => level === 0)).toBe(true);
  });

  it('gives way to the animations many times', async () => {
    const frames = vi.fn((callback: () => void) => setTimeout(callback, 0));
    vi.stubGlobal('requestAnimationFrame', frames);
    await compute(tone(440, 1));
    expect(frames.mock.calls.length).toBeGreaterThan(10);
  });

  it('stops when it is no longer needed', async () => {
    const controller = new AbortController();
    const result = computeSpectrogram(tone(440, 1), controller.signal);
    controller.abort();
    await expect(result).rejects.toThrow('aborted');
  });

  it('refuses a clip without samples', async () => {
    await expect(compute(new Float32Array(0))).rejects.toThrow(EmptyClipError);
  });
});

describe('clipSpectrogram', () => {
  it('decodes the clip at the sample rate of the backend', async () => {
    const created = vi.fn();
    vi.stubGlobal(
      'OfflineAudioContext',
      class {
        constructor(...options: number[]) {
          created(...options);
        }
        decodeAudioData = () => Promise.resolve({ getChannelData: () => tone(440, 0.5) });
      },
    );
    const { seconds } = await clipSpectrogram(new Blob(['clip']), new AbortController().signal);
    expect(seconds).toBe(0.5);
    expect(created).toHaveBeenCalledWith(1, 1, sampleRate);
  });
});
