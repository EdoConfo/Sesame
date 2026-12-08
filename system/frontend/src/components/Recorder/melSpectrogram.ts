/**
 * Turns the spectrum of an `AnalyserNode` into Mel bands and draws them as a scrolling spectrogram.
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
  /** Number of FFT bins, i.e. `AnalyserNode.frequencyBinCount`. */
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
 * Computes the level of each Mel band from a spectrum in decibels.
 *
 * The weighted average is taken on power, not on decibels, so a loud bin is not hidden by quiet
 * neighbours.
 *
 * @param spectrum - Output of `AnalyserNode.getFloatFrequencyData`, in dB.
 * @param filters - Filterbank built by {@link createMelFilterbank} for the same spectrum size.
 * @param minDecibels - Level shown as silence, e.g. `AnalyserNode.minDecibels`.
 * @param maxDecibels - Level shown as the loudest, e.g. `AnalyserNode.maxDecibels`.
 * @returns One level in [0, 1] per band.
 */
export function melBandLevels(
  spectrum: Float32Array,
  filters: readonly MelFilter[],
  minDecibels: number,
  maxDecibels: number,
): number[] {
  return filters.map(({ firstBin, weights }) => {
    let power = 0;
    let weightSum = 0;
    weights.forEach((weight, offset) => {
      const decibels = spectrum[firstBin + offset] ?? -Infinity;
      power += weight * 10 ** (decibels / 10);
      weightSum += weight;
    });
    if (weightSum === 0 || power === 0) {
      return 0;
    }
    const decibels = 10 * Math.log10(power / weightSum);
    const level = (decibels - minDecibels) / (maxDecibels - minDecibels);
    return Math.max(0, Math.min(1, level));
  });
}

/**
 * Colour of a spectrogram cell: dark blue for silence, through red, to bright yellow.
 *
 * @param level - Band level in [0, 1].
 * @returns A CSS colour.
 */
export function levelColour(level: number): string {
  const hue = 240 + 180 * level;
  const lightness = 8 + 52 * level;
  return `hsl(${hue % 360} 90% ${lightness}%)`;
}

/**
 * Shifts the spectrogram one column to the left and draws the newest frame on the right edge.
 *
 * Low frequencies are drawn at the bottom, as in the usual spectrogram layout.
 *
 * @param context - 2D context of the spectrogram canvas.
 * @param levels - Band levels in [0, 1], from the lowest to the highest band.
 */
export function drawSpectrogramColumn(
  context: CanvasRenderingContext2D,
  levels: readonly number[],
): void {
  const { width, height } = context.canvas;
  context.drawImage(context.canvas, -1, 0);
  const bandHeight = height / levels.length;
  levels.forEach((level, band) => {
    context.fillStyle = levelColour(level);
    context.fillRect(width - 1, height - (band + 1) * bandHeight, 1, Math.ceil(bandHeight));
  });
}
