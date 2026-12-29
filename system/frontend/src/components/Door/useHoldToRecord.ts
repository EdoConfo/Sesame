/**
 * Records while the door is held, and hands over the clip on release if a voice was heard in it.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { dropMicrophone, warmMicrophone } from '../Recorder/microphone.ts';
import { useRecorder, type RecorderControls } from '../Recorder/useRecorder.ts';
import { loudness, VOICE } from './loudness.ts';
import { timing } from './timing.ts';

/** Options of {@link useHoldToRecord}. */
export interface HoldToRecordOptions {
  /** Longest clip allowed, in seconds; recording stops by itself when it is reached. */
  readonly maxDurationSeconds: number;
  /** Whether a press records. */
  readonly enabled: boolean;
  /** Keeps the microphone open, so that recording starts at the press; it is closed when false. */
  readonly ready: boolean;
  /** Receives each clip that is long enough and has a voice in it. */
  readonly onClip: (clip: Blob) => void;
  /** Called when a press starts a new recording. */
  readonly onStart?: () => void;
}

/** Why a clip was not used: the press was too short, or nobody spoke. */
export type RefusalReason = 'short' | 'silent';

/** What {@link useHoldToRecord} gives to the screen. */
export interface HoldToRecordControls extends Pick<
  RecorderControls,
  'status' | 'elapsedSeconds' | 'reachedMaxDuration' | 'analyser'
> {
  /** Why the last clip was refused, null if it was not. */
  readonly refused: RefusalReason | null;
  /** Forgets why the last clip was refused, e.g. when the screen moves on. */
  readonly forget: () => void;
  /** Starts recording. */
  readonly press: () => void;
  /** Ends the recording. */
  readonly release: () => void;
}

/** How often the voice is looked for while recording, in milliseconds. */
const listenMilliseconds = 50;

/**
 * Records clips while the door is held, and refuses at once those that are useless.
 *
 * @param options - When to record, when to keep the microphone open and where to send the clips.
 * @returns The state of the recorder and the actions to drive it.
 */
export function useHoldToRecord({
  maxDurationSeconds,
  enabled,
  ready,
  onClip,
  onStart,
}: HoldToRecordOptions): HoldToRecordControls {
  const held = useRef(false);
  const startedAt = useRef(0);
  /** Milliseconds with a voice in the clip, or null if there is no way to tell. */
  const voiced = useRef<number | null>(null);
  const [refused, setRefused] = useState<RefusalReason | null>(null);
  const { status, elapsedSeconds, reachedMaxDuration, analyser, start, stop } = useRecorder({
    maxDurationSeconds,
    keepOpen: ready,
    onRecorded: (clip) => {
      if (performance.now() - startedAt.current < timing.minHoldMs) {
        setRefused('short');
      } else if (voiced.current !== null && voiced.current < timing.minVoiceMs) {
        // Silence says nothing about who is there, so telling it at once gives nothing away.
        setRefused('silent');
      } else {
        onClip(clip);
      }
    },
  });

  useEffect(() => {
    if (!ready) {
      return;
    }
    const followVisibility = () => {
      if (document.hidden) {
        dropMicrophone();
      } else {
        void warmMicrophone();
      }
    };
    followVisibility();
    document.addEventListener('visibilitychange', followVisibility);
    return () => {
      document.removeEventListener('visibilitychange', followVisibility);
      dropMicrophone();
    };
  }, [ready]);

  useEffect(() => {
    if (analyser === null) {
      return;
    }
    const measure = loudness(analyser);
    let last = performance.now();
    const timer = setInterval(() => {
      const now = performance.now();
      // A suspended context always measures silence: the backend judges the clip instead.
      if (analyser.context.state === 'running') {
        voiced.current = (voiced.current ?? 0) + (measure() > VOICE ? now - last : 0);
      }
      last = now;
    }, listenMilliseconds);
    return () => clearInterval(timer);
  }, [analyser]);

  useEffect(() => {
    if (status !== 'recording') {
      return;
    }
    startedAt.current = performance.now();
    // The person let go while the browser was still opening the microphone.
    if (!held.current) {
      stop();
    }
  }, [status, stop]);

  const press = useCallback(() => {
    if (!enabled || held.current || status === 'requesting' || status === 'recording') {
      return;
    }
    held.current = true;
    voiced.current = null;
    setRefused(null);
    onStart?.();
    void start();
  }, [enabled, onStart, start, status]);

  const release = useCallback(() => {
    held.current = false;
    stop();
  }, [stop]);

  const forget = useCallback(() => setRefused(null), []);

  return {
    status,
    elapsedSeconds,
    reachedMaxDuration,
    analyser,
    refused,
    forget,
    press,
    release,
  };
}
