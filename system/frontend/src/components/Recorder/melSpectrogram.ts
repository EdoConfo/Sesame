/**
 * Turns a power spectrum into Mel bands.
 */

/** A triangular Mel filter: the first FFT bin it covers and the weight of each covered bin. */
export interface MelFilter {
  /** Index of the first FFT bin with a non-zero weight. */
  readonly firstBin: number;
  /** Weights in [0, 1] of the bins starting at {@link firstBin}. */
  readonly weights: readonly number[];
}

/** What {@link createMelFilterbank} needs to know about the spectrum. */
export interface MelFilterbankOptions {
  /** Number of FFT bins, from 0 Hz up to the Nyquist frequency. */
  readonly binCount: number;
  /** Sample rate of the audio, in Hz. */
  readonly sampleRate: number;
  /** Number of Mel bands to compute. */
  readonly bandCount: number;
  /** Highest frequency shown, in Hz; capped at the Nyquist frequency. */
  readonly maxFrequency: number;
}

/**
 * Converts a frequency to the Mel scale.
 *
 * Uses the HTK formula (O'Shaughnessy, 1987), the most common one in speech processing.
 *
 * @param frequency - Frequency in Hz.
 * @returns The same frequency in mel.
 */
export function hertzToMel(frequency: number): number {
  return 2595 * Math.log10(1 + frequency / 700);
}

/**
 * Converts a Mel value back to a frequency.
 *
 * @param mel - Value in mel.
 * @returns The frequency in Hz.
 */
export function melToHertz(mel: number): number {
  return 700 * (10 ** (mel / 2595) - 1);
}

/**
 * Builds triangular filters evenly spaced on the Mel scale, from 0 Hz to the maximum frequency.
 *
 * @param options - Size of the spectrum and of the filterbank.
 * @returns One filter per band, from the lowest to the highest frequency.
 */
export function createMelFilterbank(options: MelFilterbankOptions): MelFilter[] {
  const { binCount, sampleRate, bandCount } = options;
  const nyquist = sampleRate / 2;
  const maxMel = hertzToMel(Math.min(options.maxFrequency, nyquist));
  const binWidth = nyquist / binCount;
  // Each band needs its left edge, centre and right edge: bandCount + 2 evenly spaced points.
  const edges = Array.from({ length: bandCount + 2 }, (_, index) =>
    melToHertz((maxMel * index) / (bandCount + 1)),
  );

  return Array.from({ length: bandCount }, (_, band) => {
    const left = edges[band] ?? 0;
    const centre = edges[band + 1] ?? 0;
    const right = edges[band + 2] ?? 0;
    const firstBin = Math.floor(left / binWidth);
    const lastBin = Math.min(binCount - 1, Math.ceil(right / binWidth));
    const weights: number[] = [];
    for (let bin = firstBin; bin <= lastBin; bin += 1) {
      const frequency = bin * binWidth;
      const rising = (frequency - left) / (centre - left);
      const falling = (right - frequency) / (right - centre);
      weights.push(Math.max(0, Math.min(rising, falling)));
    }
    // Low bands can be narrower than one bin: keep the nearest bin so no band is always empty.
    if (weights.every((weight) => weight === 0)) {
      const nearest = Math.min(binCount - 1, Math.round(centre / binWidth));
      return { firstBin: nearest, weights: [1] };
    }
    return { firstBin, weights };
  });
}

/**
 * Computes the level of each Mel band from a power spectrum.
 *
 * The weighted average is taken on power, not on decibels, so a loud bin is not hidden by quiet
 * neighbours.
 *
 * @param power - Power of each FFT bin.
 * @param filters - Filterbank built by {@link createMelFilterbank} for the same spectrum size.
 * @returns One level per band, in dB; `-Infinity` for a band without any sound.
 */
export function melBandDecibels(power: Float32Array, filters: readonly MelFilter[]): number[] {
  return filters.map(({ firstBin, weights }) => {
    let sum = 0;
    let weightSum = 0;
    for (let offset = 0; offset < weights.length; offset += 1) {
      const weight = weights[offset] ?? 0;
      sum += weight * (power[firstBin + offset] ?? 0);
      weightSum += weight;
    }
    return 10 * Math.log10(sum / weightSum);
  });
}
