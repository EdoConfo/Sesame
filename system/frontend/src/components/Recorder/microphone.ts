/**
 * The microphone, kept open between one recording and the next.
 *
 * Opening it takes up to a second on a phone, and the first words would be lost. Nothing is
 * recorded while it waits: a clip exists only between a press and its release.
 */
import { recorderAudioConstraints } from './audioConstraints.ts';

/** An open microphone, with the analyser that measures its sound. */
export interface Microphone {
  readonly stream: MediaStream;
  readonly audioContext: AudioContext | null;
  /** Null if Web Audio is not available: the clip is still recorded. */
  readonly analyser: AnalyserNode | null;
}

/** How long the microphone waits for a recording before it is closed, in milliseconds. */
const idleMilliseconds = 60_000;

/** FFT size of the analyser: 1024 bins, about 23 Hz each at 48 kHz, enough for speech. */
const analyserFftSize = 2048;

// The microphone is one for the whole page, so its state is shared by every component.

/** The opening ahead of time in progress; it never rejects. */
let opening: Promise<void> | null = null;
/** Open and waiting for a recording. */
let ready: Microphone | null = null;
/** In use by a recording, and to be kept open after it. */
let taken: Microphone | null = null;
let idleTimer: ReturnType<typeof setTimeout> | undefined;
/** Grows every time the microphone is dropped, to recognize one that was still opening then. */
let era = 0;

/**
 * Closes a microphone for good.
 *
 * @param microphone - The microphone, which cannot be used any more.
 */
export function closeMicrophone(microphone: Microphone): void {
  if (taken === microphone) {
    taken = null;
  }
  microphone.stream.getTracks().forEach((track) => track.stop());
  if (microphone.audioContext !== null && microphone.audioContext.state !== 'closed') {
    void microphone.audioContext.close();
  }
}

/** Tells whether the microphone still gives sound: the system may take it away at any time. */
function isAlive({ stream }: Microphone): boolean {
  return stream.getAudioTracks().some((track) => track.readyState === 'live' && !track.muted);
}

async function openMicrophone(): Promise<Microphone> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: recorderAudioConstraints });
  if (typeof AudioContext === 'undefined') {
    return { stream, audioContext: null, analyser: null };
  }
  const audioContext = new AudioContext();
  const analyser = audioContext.createAnalyser();
  analyser.fftSize = analyserFftSize;
  audioContext.createMediaStreamSource(stream).connect(analyser);
  return { stream, audioContext, analyser };
}

/** Keeps an open microphone for the next recording, for a limited time. */
function keepReady(microphone: Microphone): void {
  if (ready !== null && ready !== microphone) {
    closeMicrophone(ready);
  }
  ready = microphone;
  clearTimeout(idleTimer);
  idleTimer = setTimeout(dropMicrophone, idleMilliseconds);
}

/**
 * Gives the microphone for one recording, at once if it is already open.
 *
 * End the recording with {@link returnMicrophone} or {@link closeMicrophone}.
 *
 * @returns The open microphone. Rejects with the error of the browser if it cannot be opened.
 */
export async function takeMicrophone(): Promise<Microphone> {
  const wantedEra = era;
  if (opening !== null) {
    await opening;
  }
  clearTimeout(idleTimer);
  let microphone = ready;
  ready = null;
  if (microphone !== null && !isAlive(microphone)) {
    closeMicrophone(microphone);
    microphone = null;
  }
  microphone ??= await openMicrophone();
  // A phone keeps the sound suspended until the page is touched.
  if (microphone.audioContext?.state === 'suspended') {
    void microphone.audioContext.resume();
  }
  // Dropped while it was opening: it serves this recording, but it is not kept after it.
  taken = wantedEra === era ? microphone : null;
  return microphone;
}

/**
 * Ends a recording, keeping the microphone open for the next one unless it was dropped meanwhile.
 *
 * @param microphone - The microphone given by {@link takeMicrophone}.
 */
export function returnMicrophone(microphone: Microphone): void {
  if (taken === microphone && isAlive(microphone)) {
    taken = null;
    keepReady(microphone);
  } else {
    closeMicrophone(microphone);
  }
}

/** Closes the microphone, or lets it close at the end of the recording in progress. */
export function dropMicrophone(): void {
  era += 1;
  clearTimeout(idleTimer);
  taken = null;
  if (ready !== null) {
    closeMicrophone(ready);
    ready = null;
  }
}

/** Tells whether the person has already allowed the microphone, without asking. */
async function isAllowed(): Promise<boolean> {
  try {
    const { state } = await navigator.permissions.query({ name: 'microphone' });
    return state === 'granted';
  } catch {
    // Some browsers cannot tell: the first press asks for the microphone.
    return false;
  }
}

/** Opens the microphone ahead of time, only if the person has already allowed it. */
export async function warmMicrophone(): Promise<void> {
  const wantedEra = era;
  if (!(await isAllowed())) {
    return;
  }
  if (wantedEra !== era || ready !== null || opening !== null || taken !== null) {
    return;
  }
  opening = openMicrophone()
    .then((microphone) => {
      if (wantedEra === era) {
        keepReady(microphone);
      } else {
        closeMicrophone(microphone);
      }
    })
    .catch(() => {
      // The first press tries again, and reports any problem.
    })
    .finally(() => {
      opening = null;
    });
  await opening;
}
