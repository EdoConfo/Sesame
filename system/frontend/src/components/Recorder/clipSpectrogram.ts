/**
 * Computes the Mel spectrogram of a recorded clip, a little at a time.
 */
import { createMelFilterbank, melBandDecibels } from './melSpectrogram.ts';
import { createPowerSpectrum } from './powerSpectrum.ts';

/** Sample rate the clips are read at, in Hz: the one used by the backend. */
const sampleRate = 16_000;

/** Samples in each frame: 32 ms, short enough for the voice to stay the same inside it. */
const frameLength = 512;

/** FFT size: frames are padded with zeros, or the low Mel bands would share the same few bins. */
const fftSize = 1024;

/** Number of Mel bands. */
const bandCount = 64;

/** Shortest distance between two frames, in samples: 10 ms, the usual one for speech. */
const minHopLength = 160;

/** Most frames computed for a clip: a longer one gets sparser frames, as the picture is no wider. */
const maxFrames = 480;

/** Levels this far below the loudest one are shown as silence, in dB. */
const dynamicRange = 70;

/** Frames computed for each clip before giving way to the animations: a fraction of a millisecond. */
const framesPerTurn = 4;

/** Mel spectrogram of a clip. */
export interface ClipSpectrogramData {
  /** Length of the clip, in seconds. */
  readonly seconds: number;
  /** One column per frame, each with a level in [0, 1] per band, from the lowest frequency. */
  readonly columns: readonly (readonly number[])[];
}

/** Raised when a clip holds no sound that can be analysed. */
export class EmptyClipError extends Error {
  constructor() {
    super('The clip has no samples.');
  }
}

/** Waits for the next animation frame, so that the page can draw the current one. */
function nextFrame(): Promise<void> {
  return new Promise((resolve) => {
    requestAnimationFrame(() => resolve());
  });
}

/**
 * Computes the spectrogram of some samples, without ever holding the page for long.
 *
 * Levels are relative to the loudest one of the clip, because the browser does not adjust the
 * volume of the microphone and a soft voice would otherwise be hardly visible.
 *
 * @param samples - Mono samples in [-1, 1], at 16 kHz.
 * @param signal - Stops the work when it is no longer needed.
 * @returns The length and the levels of the clip. Rejects with {@link EmptyClipError} if there
 *   are no samples, or with the reason of the signal if it was aborted.
 */
export async function computeSpectrogram(
  samples: Float32Array,
  signal: AbortSignal,
): Promise<ClipSpectrogramData> {
  if (samples.length === 0) {
    throw new EmptyClipError();
  }
  const filters = createMelFilterbank({
    binCount: fftSize / 2,
    sampleRate,
    bandCount,
    maxFrequency: sampleRate / 2,
  });
  const powerSpectrum = createPowerSpectrum(fftSize);
  // Hann window: a frame cut sharply would show frequencies that are not in the voice.
  const window = Float32Array.from(
    { length: frameLength },
    (_, index) => 0.5 - 0.5 * Math.cos((2 * Math.PI * index) / frameLength),
  );
  const hopLength = Math.max(minHopLength, samples.length / maxFrames);
  const frameCount = Math.max(1, Math.floor(samples.length / hopLength));

  const decibels: number[][] = [];
  let loudest = -Infinity;
  for (let index = 0; index < frameCount; index += 1) {
    if (index % framesPerTurn === 0) {
      await nextFrame();
      signal.throwIfAborted();
    }
    const start = Math.floor(index * hopLength);
    const frame = new Float32Array(fftSize);
    for (let offset = 0; offset < frameLength; offset += 1) {
      frame[offset] = (samples[start + offset] ?? 0) * (window[offset] ?? 0);
    }
    const bands = melBandDecibels(powerSpectrum(frame), filters);
    loudest = Math.max(loudest, ...bands);
    decibels.push(bands);
  }

  // In a clip of pure zeros every level is minus infinity, and so is the loudest one.
  const level = (value: number) =>
    value === -Infinity ? 0 : Math.max(0, 1 + (value - loudest) / dynamicRange);
  return {
    seconds: samples.length / sampleRate,
    columns: decibels.map((bands) => bands.map(level)),
  };
}

/**
 * Reads a recorded clip and computes its spectrogram; the clip never leaves the page.
 *
 * @param clip - Clip in any format that the browser can decode.
 * @param signal - Stops the work when it is no longer needed.
 * @returns The spectrogram. Rejects if the browser cannot decode the clip, if the clip is empty
 *   or if the signal was aborted.
 */
export async function clipSpectrogram(
  clip: Blob,
  signal: AbortSignal,
): Promise<ClipSpectrogramData> {
  const data = await clip.arrayBuffer();
  signal.throwIfAborted();
  // An offline context decodes away from the page, resamples, and never touches the speakers. Its
  // own length is not used, but it cannot be zero.
  const audio = await new OfflineAudioContext(1, 1, sampleRate).decodeAudioData(data);
  signal.throwIfAborted();
  return computeSpectrogram(audio.getChannelData(0), signal);
}
