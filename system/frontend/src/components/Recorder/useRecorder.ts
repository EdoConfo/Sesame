/**
 * Records one clip from the microphone with `MediaRecorder`, and exposes its live spectrum.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  closeMicrophone,
  returnMicrophone,
  takeMicrophone,
  type Microphone,
} from './microphone.ts';

/** Where the recorder is in its life cycle. */
export type RecorderStatus =
  'idle' | 'requesting' | 'recording' | 'recorded' | 'denied' | 'unavailable';

/** Options of {@link useRecorder}. */
export interface UseRecorderOptions {
  /** Longest clip allowed, in seconds; recording stops by itself when it is reached. */
  readonly maxDurationSeconds: number;
  /** Receives each finished clip. */
  readonly onRecorded: (clip: Blob) => void;
  /** Keeps the microphone open after a clip, so that the next one starts at once. */
  readonly keepOpen?: boolean;
  /** Called when a recorded clip is discarded to record it again. */
  readonly onDiscarded?: () => void;
}

/** What {@link useRecorder} gives to the component. */
export interface RecorderControls {
  readonly status: RecorderStatus;
  /** Seconds recorded so far in the current or last clip. */
  readonly elapsedSeconds: number;
  /** True if the last clip was stopped because it reached the maximum length. */
  readonly reachedMaxDuration: boolean;
  /** Analyser of the microphone while recording, null otherwise. */
  readonly analyser: AnalyserNode | null;
  /** Asks for the microphone and starts recording. */
  readonly start: () => Promise<void>;
  /** Stops recording; the clip is then passed to `onRecorded`. */
  readonly stop: () => void;
  /** Discards the recorded clip and records a new one. */
  readonly retry: () => Promise<void>;
}

/** How often the elapsed time is refreshed and checked against the maximum, in milliseconds. */
const tickMilliseconds = 100;

/** Error names the browser uses when the person or a policy refuses the microphone. */
const deniedErrorNames = new Set(['NotAllowedError', 'SecurityError']);

/** Everything opened for one recording, closed together when it ends. */
interface Session {
  readonly microphone: Microphone;
  readonly recorder: MediaRecorder;
  readonly timer: ReturnType<typeof setInterval>;
}

function microphoneSupported(): boolean {
  return (
    typeof navigator.mediaDevices?.getUserMedia === 'function' &&
    typeof MediaRecorder !== 'undefined'
  );
}

function closeSession(session: Session, keepOpen: boolean): void {
  clearInterval(session.timer);
  if (keepOpen) {
    returnMicrophone(session.microphone);
  } else {
    closeMicrophone(session.microphone);
  }
}

/**
 * Records clips from the microphone, with browser audio processing disabled.
 *
 * @param options - Maximum length and where to send the clips.
 * @returns The recorder state and the actions to drive it.
 */
export function useRecorder(options: UseRecorderOptions): RecorderControls {
  const { maxDurationSeconds, keepOpen = false } = options;
  const [status, setStatus] = useState<RecorderStatus>('idle');
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [reachedMaxDuration, setReachedMaxDuration] = useState(false);
  const [analyser, setAnalyser] = useState<AnalyserNode | null>(null);
  const sessionRef = useRef<Session | null>(null);
  const mountedRef = useRef(false);
  const callbacksRef = useRef(options);

  // Callbacks are read when a clip ends, so the latest ones are used even if the parent re-renders.
  useEffect(() => {
    callbacksRef.current = options;
  });

  const stop = useCallback(() => {
    const session = sessionRef.current;
    if (session !== null && session.recorder.state !== 'inactive') {
      session.recorder.stop();
    }
  }, []);

  const start = useCallback(async () => {
    if (sessionRef.current !== null) {
      return;
    }
    if (!microphoneSupported()) {
      setStatus('unavailable');
      return;
    }
    setStatus('requesting');
    setElapsedSeconds(0);
    setReachedMaxDuration(false);

    let microphone: Microphone;
    try {
      microphone = await takeMicrophone();
    } catch (error) {
      const denied = error instanceof DOMException && deniedErrorNames.has(error.name);
      setStatus(denied ? 'denied' : 'unavailable');
      return;
    }

    // The component disappeared while the microphone was opening: nobody could stop the clip.
    if (!mountedRef.current) {
      closeMicrophone(microphone);
      return;
    }

    const recorder = new MediaRecorder(microphone.stream);
    const chunks: Blob[] = [];
    const startedAt = performance.now();
    const timer = setInterval(() => {
      const elapsed = (performance.now() - startedAt) / 1000;
      if (elapsed >= maxDurationSeconds) {
        setElapsedSeconds(maxDurationSeconds);
        setReachedMaxDuration(true);
        stop();
      } else {
        setElapsedSeconds(elapsed);
      }
    }, tickMilliseconds);
    const session: Session = { microphone, recorder, timer };
    sessionRef.current = session;

    recorder.addEventListener('dataavailable', (event) => {
      if (event.data.size > 0) {
        chunks.push(event.data);
      }
    });
    recorder.addEventListener('stop', () => {
      // Stopping the tracks on unmount also ends the recorder: that clip is dropped on purpose.
      if (sessionRef.current !== session) {
        return;
      }
      closeSession(session, keepOpen);
      sessionRef.current = null;
      setAnalyser(null);
      setStatus('recorded');
      callbacksRef.current.onRecorded(new Blob(chunks, { type: recorder.mimeType }));
    });

    recorder.start();
    setAnalyser(microphone.analyser);
    setStatus('recording');
  }, [keepOpen, maxDurationSeconds, stop]);

  const retry = useCallback(async () => {
    callbacksRef.current.onDiscarded?.();
    await start();
  }, [start]);

  // Release the microphone if the component disappears while recording, without emitting a clip.
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      const session = sessionRef.current;
      if (session !== null) {
        sessionRef.current = null;
        closeSession(session, false);
      }
    };
  }, []);

  return { status, elapsedSeconds, reachedMaxDuration, analyser, start, stop, retry };
}
