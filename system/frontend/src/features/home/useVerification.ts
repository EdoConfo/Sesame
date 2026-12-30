/**
 * Verification behind the door: name, personal questions, digits, outcome.
 */
import { useState } from 'react';
import type { ApiClient, components } from '../../api/client.ts';
import { timing } from '../../components/Door/timing.ts';
import type { MessageKey } from '../../i18n/en.ts';
import type { Language } from '../../i18n/languages.ts';
import type { DemoDetails, StepClip } from '../demo/index.ts';
import { clipForm, errorMessageKey, isSessionOver } from '../verification/index.ts';
import { failureOf, must, wait } from './api.ts';

/** Final decision returned by the backend. */
type Outcome = components['schemas']['VerificationResultResponse']['outcome'];

/** Longest first clip, in seconds: the server tells its own limit only when the session starts. */
const firstClipSeconds = 30;

/** Where the person is in the verification. */
interface Progress {
  /** What is expected now; `stuck` means that the next step could not be loaded. */
  readonly phase: 'name' | 'question' | 'digits' | 'stuck' | 'result';
  /** Null until the first clip is sent, and again once the server ends the session. */
  readonly sessionId: string | null;
  /** Longest clip accepted by the server, in seconds. */
  readonly maxClipSeconds: number;
  /** The question to answer, or the digits to repeat. */
  readonly text: string;
  /** When the time to answer ends, in milliseconds since the epoch. */
  readonly deadline: number;
  /** Decision of the session, once the digits are sent. */
  readonly outcome: Outcome | null;
  /** Scores, thresholds and checks behind the decision; null unless demo mode is on. */
  readonly demo: DemoDetails | null;
  /** Clips taken by the server, in order, for the demo analysis; empty when it is not shown. */
  readonly clips: readonly StepClip[];
}

const initialProgress: Progress = {
  phase: 'name',
  sessionId: null,
  maxClipSeconds: firstClipSeconds,
  text: '',
  deadline: 0,
  outcome: null,
  demo: null,
  clips: [],
};

/** What {@link useVerification} gives to the screen. */
export interface VerificationControls extends Omit<Progress, 'outcome'> {
  /** True while a request is in progress. */
  readonly busy: boolean;
  /** True during the "received" animation, which starts with each clip sent. */
  readonly received: boolean;
  /** Message of the last failure, or null. */
  readonly error: MessageKey | null;
  /** True before anything is sent, when the other controls of the home may show. */
  readonly atRest: boolean;
  /** True if the person got in; a silent alarm counts as an access. */
  readonly granted: boolean;
  /** Sends the clip of the current step and moves to the next one. */
  readonly send: (clip: Blob) => Promise<void>;
  /** Loads again the next step, when the phase is `stuck`. */
  readonly retry: () => Promise<void>;
  readonly clearError: () => void;
  /** Goes back to the start, for a new session. */
  readonly reset: () => void;
}

/**
 * Loads what comes after an accepted clip: another question, or the digits.
 *
 * The server starts the time limit when it serves the step, so this is called only when the
 * person can see it.
 */
async function loadNextStep(api: ApiClient, sessionId: string): Promise<Partial<Progress>> {
  const params = { path: { session_id: sessionId } };
  const next = await must(api.GET('/sessions/{session_id}/question', { params }));
  if (!next.done && next.question != null) {
    return {
      phase: 'question',
      text: next.question,
      deadline: Date.now() + next.answer_timeout_s * 1000,
    };
  }
  const challenge = await must(api.GET('/sessions/{session_id}/challenge', { params }));
  return {
    phase: 'digits',
    text: challenge.digits,
    deadline: Date.now() + challenge.timeout_s * 1000,
  };
}

/**
 * Drives a verification, one clip at a time.
 *
 * Nothing between one step and the next depends on the answer: the "received" animation always has
 * the same length and the questions are not counted. A refused clip leaves the person on the same
 * step, with its time limit still running; when the session can no longer go on, the person is
 * back at the start.
 *
 * @param api - Client for the backend API.
 * @param language - Language of the questions and of the spoken clips.
 * @param keepClips - Whether the clips stay in the page for the demo analysis, until the session
 *   is over or a new one starts.
 * @returns The state of the verification and the actions to drive it.
 */
export function useVerification(
  api: ApiClient,
  language: Language,
  keepClips: boolean,
): VerificationControls {
  const [progress, setProgress] = useState<Progress>(initialProgress);
  const [busy, setBusy] = useState(false);
  const [received, setReceived] = useState(false);
  const [error, setError] = useState<MessageKey | null>(null);
  const { phase, sessionId, outcome, clips, ...shown } = progress;

  const advance = (change: Partial<Progress>) => {
    setProgress((previous) => ({ ...previous, ...change }));
  };

  const fail = (thrown: unknown, change: Partial<Progress> = {}) => {
    const failure = failureOf(thrown);
    setError(errorMessageKey(failure));
    if (isSessionOver(failure)) {
      setProgress(initialProgress);
    } else {
      advance(change);
    }
  };

  const send = async (clip: Blob) => {
    setBusy(true);
    setReceived(true);
    setError(null);
    // It ends on its own clock, not when the server answers, or its length would be a hint.
    const animation = wait(timing.receivedMs).then(() => setReceived(false));
    // Placeholder for the generated types: the serializer sends the Blob (see clipForm).
    const upload = { body: { audio: '' }, bodySerializer: () => clipForm(clip) };
    // Set when the server has taken the clip, which then must not be sent again.
    let taken = false;
    try {
      let id = sessionId;
      if (id === null) {
        const session = await must(api.POST('/sessions', { body: { language } }));
        id = session.session_id;
        advance({ sessionId: id, maxClipSeconds: session.max_clip_s });
      }
      const params = { path: { session_id: id } };
      if (phase === 'digits') {
        const result = await must(api.POST('/sessions/{session_id}/digits', { params, ...upload }));
        await animation;
        const demo = result.demo ?? null;
        advance({
          phase: 'result',
          outcome: result.outcome,
          demo,
          // Only now the server tells whether the demo mode is on.
          clips:
            demo !== null && keepClips
              ? [...clips, { step: phase, number: 1, clip, analysis: result.analysis ?? null }]
              : [],
        });
        return;
      }
      const reply = await must(
        phase === 'name'
          ? api.POST('/sessions/{session_id}/name', { params, ...upload })
          : api.POST('/sessions/{session_id}/answer', { params, ...upload }),
      );
      taken = true;
      if (keepClips) {
        const step = phase === 'name' ? 'name' : 'question';
        const number = clips.filter((sent) => sent.step === step).length + 1;
        advance({ clips: [...clips, { step, number, clip, analysis: reply.analysis ?? null }] });
      }
      await animation;
      advance(await loadNextStep(api, id));
    } catch (thrown) {
      await animation;
      fail(thrown, taken ? { phase: 'stuck' } : {});
    } finally {
      setBusy(false);
    }
  };

  const retry = async () => {
    if (sessionId === null) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      advance(await loadNextStep(api, sessionId));
    } catch (thrown) {
      fail(thrown);
    } finally {
      setBusy(false);
    }
  };

  return {
    ...shown,
    clips,
    phase,
    sessionId,
    busy,
    received,
    error,
    atRest: phase === 'name' && sessionId === null && !busy,
    granted: outcome !== null && outcome !== 'reject',
    send,
    retry,
    clearError: () => setError(null),
    reset: () => {
      setProgress(initialProgress);
      setError(null);
    },
  };
}
