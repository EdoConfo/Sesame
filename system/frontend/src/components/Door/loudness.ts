/**
 * Loudness of the microphone, on the scale of the ear.
 */

/** Level of a silent room, in dB relative to full scale. */
const quietDb = -52;

/** Level of a loud voice near the microphone, in dB relative to full scale. */
const loudDb = -14;

/** Loudness in [0, 1] above which a sound counts as a voice. */
export const VOICE = 0.2;

/**
 * Prepares the measure of the loudness of a microphone.
 *
 * @param analyser - Analyser connected to the microphone.
 * @returns A function that returns the loudness of this moment, in [0, 1].
 */
export function loudness(analyser: AnalyserNode): () => number {
  const samples = new Float32Array(analyser.fftSize);
  return () => {
    analyser.getFloatTimeDomainData(samples);
    const power = samples.reduce((sum, x) => sum + x * x, 0) / samples.length;
    // Decibels, because a voice that sounds twice as loud has ten times the power. The small
    // constant keeps the logarithm finite in a perfect silence.
    const db = 10 * Math.log10(power + 1e-10);
    return Math.max(0, Math.min(1, (db - quietDb) / (loudDb - quietDb)));
  };
}
