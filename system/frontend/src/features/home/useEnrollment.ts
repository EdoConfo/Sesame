/**
 * Enrollment behind the door: typed name, recordings of the name, personal questions.
 */
import { useState } from 'react';
import type { ApiClient, components } from '../../api/client.ts';
import type { MessageKey } from '../../i18n/en.ts';
import type { Language } from '../../i18n/languages.ts';
import type { ClipAnalysis, StepClip } from '../demo/index.ts';
import {
  clipForm,
  errorMessageKey,
  isClipMissing,
  isEnrollmentGone,
  isNameTaken,
  isReplyLost,
} from '../enrollment/index.ts';
import { failureOf, must } from './api.ts';

/** A question assigned to the enrollment, with its text in the enrollment language. */
type AssignedQuestion = components['schemas']['AssignedQuestionResponse'];

/** Where the person is in the enrollment. */
interface Progress {
  /** What is expected now; `ready` explains the questions before the first one. */
  readonly phase: 'name' | 'voice' | 'ready' | 'questions' | 'done';
  /** Null until the enrollment is started, and again if the server forgets it. */
  readonly enrollmentId: string | null;
  /** Name the enrollment was started with. */
  readonly name: string;
  /** Language the enrollment was started with. */
  readonly language: Language | null;
  readonly questions: readonly AssignedQuestion[];
  /** Recordings of the name needed before the questions. */
  readonly minTakes: number;
  /** Longest clip accepted by the server, in seconds. */
  readonly maxClipSeconds: number;
  /** Recording of the name on the screen, counted from zero. */
  readonly take: number;
  /** Question on the screen, counted from zero. */
  readonly answer: number;
  /** Recordings already sent, of the name and of the answers together. */
  readonly sent: number;
  /** Recording the server may have although its reply was lost, counted from zero; or null. */
  readonly unsure: number | null;
  /** Clip recorded and not sent yet. */
  readonly clip: Blob | null;
  /** Clips already sent, by position: only to listen to them again, until the end. */
  readonly kept: Readonly<Record<number, Blob>>;
  /** Clips taken by the server for the demo analysis, the latest at the end; one for each step. */
  readonly clips: readonly StepClip[];
  /** True when finishing failed, so the person can only try again or go back. */
  readonly finishFailed: boolean;
  /** True once the reply to a request to finish was lost: the profile may be stored already. */
  readonly finishLost: boolean;
  /** False at the end if the server never confirmed it: a profile with this name is stored. */
  readonly confirmed: boolean;
}

const initialProgress: Progress = {
  phase: 'name',
  enrollmentId: null,
  name: '',
  language: null,
  questions: [],
  minTakes: 0,
  // Never used to record: the server tells its own limit when the enrollment starts.
  maxClipSeconds: 0,
  take: 0,
  answer: 0,
  sent: 0,
  unsure: null,
  clip: null,
  kept: {},
  clips: [],
  finishFailed: false,
  finishLost: false,
  confirmed: true,
};

/** What {@link useEnrollment} gives to the screen. */
export interface EnrollmentControls extends Pick<
  Progress,
  | 'phase'
  | 'questions'
  | 'minTakes'
  | 'maxClipSeconds'
  | 'take'
  | 'answer'
  | 'clips'
  | 'finishFailed'
  | 'confirmed'
> {
  /** True while a request is in progress. */
  readonly busy: boolean;
  /** Message of the last failure, or null. */
  readonly error: MessageKey | null;
  /** True while the name is asked, when the other controls of the home may show. */
  readonly atRest: boolean;
  /** Number of recordings of the whole enrollment. */
  readonly total: number;
  /** Recordings already sent. */
  readonly completed: number;
  /** Recording on the screen, counted from zero. */
  readonly current: number;
  /** True if the step on the screen is a recording, to make or to replace. */
  readonly canRecord: boolean;
  /** Clip of the step on the screen, the new one or else the one already sent; null if none. */
  readonly playable: Blob | null;
  /** True if {@link next} has something to do. */
  readonly canGoOn: boolean;
  /** Starts the enrollment, or goes on with the one in progress if nothing changed. */
  readonly start: (name: string) => void;
  /** Goes to the next step, after sending the new clip if there is one; it replaces the old. */
  readonly next: () => void;
  /** Goes to the previous step, keeping what was already sent. */
  readonly back: () => void;
  /** Keeps the clip just recorded, or drops it if null. */
  readonly setClip: (clip: Blob | null) => void;
  readonly clearError: () => void;
  /** Forgets everything, clips included. */
  readonly reset: () => void;
}

/**
 * Drives an enrollment, one recording at a time.
 *
 * Unlike in a verification nothing has to be hidden: the progress is shown, and each clip can be
 * listened to and recorded again, also after it was sent: until the server accepts the new clip,
 * the old one is still good. When the reply to a clip is lost, the next clip of that step replaces
 * the one the server may already have. When the server no longer knows the enrollment, the person
 * is back at the name, unless the reply to finish was lost and the profile turns out to be stored.
 *
 * @param api - Client for the backend API.
 * @param language - Language of the questions and of the spoken answers.
 * @returns The state of the enrollment and the actions to drive it.
 */
export function useEnrollment(api: ApiClient, language: Language): EnrollmentControls {
  const [progress, setProgress] = useState<Progress>(initialProgress);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<MessageKey | null>(null);
  const { phase, enrollmentId, questions, minTakes, take, answer, sent, clip, kept, clips } =
    progress;
  const { finishFailed, finishLost, confirmed, unsure } = progress;

  const recording = (phase === 'voice' || phase === 'questions') && !finishFailed;
  let current = 0;
  if (phase === 'voice') {
    current = take;
  } else if (phase !== 'name') {
    current = minTakes + answer;
  }
  const alreadySent = recording && current < sent;

  const advance = (change: Partial<Progress>) => {
    setProgress((previous) => ({ ...previous, ...change }));
  };

  /**
   * Finds out why the server no longer knows an enrollment whose reply to finish was lost.
   *
   * The name was free when the enrollment started, so if it is taken now the profile is stored. It
   * is not a certain proof, because someone else could have enrolled with it meanwhile. If the name
   * is still free this starts another enrollment, which holds no recordings and expires unused.
   *
   * @param gone - The failure telling that the server does not know the enrollment.
   * @returns The same failure if no profile is stored, otherwise the one of the name.
   */
  const explainGone = async (gone: unknown): Promise<unknown> => {
    try {
      const body = { name: progress.name, language: progress.language ?? language };
      await must(api.POST('/enrollments', { body }));
      return gone;
    } catch (thrown) {
      return failureOf(thrown);
    }
  };

  /** Runs a sequence of requests, tracking the busy flag and the error to show. */
  const run = async (requests: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await requests();
    } catch (thrown) {
      let failure = failureOf(thrown);
      if (finishLost && isEnrollmentGone(failure)) {
        failure = await explainGone(failure);
        if (isNameTaken(failure)) {
          advance({ phase: 'done', finishFailed: false, confirmed: false, clip: null, kept: {} });
          return;
        }
      }
      setError(errorMessageKey(failure));
      if (isEnrollmentGone(failure)) {
        setProgress(initialProgress);
      } else {
        // A refused clip is of no use: the person records it again, or keeps the one already sent.
        advance({ clip: null });
      }
    } finally {
      setBusy(false);
    }
  };

  const finish = async (id: string) => {
    try {
      const params = { path: { enrollment_id: id } };
      await must(api.POST('/enrollments/{enrollment_id}/finish', { params }));
    } catch (thrown) {
      advance({ finishFailed: true, finishLost: finishLost || isReplyLost(failureOf(thrown)) });
      throw thrown;
    }
    advance({ phase: 'done', finishFailed: false, kept: {} });
  };

  /**
   * Sends a clip, as a new one or in place of the one the server has, and returns its analysis,
   * or null if the demo mode is off.
   */
  const send = async (id: string, audio: Blob, replace: boolean): Promise<ClipAnalysis | null> => {
    // Placeholder for the generated types: the serializer sends the Blob (see clipForm).
    const body = { body: { audio: '' }, bodySerializer: () => clipForm(audio) };
    const question = questions[answer];
    if (phase === 'voice' && replace) {
      // The server counts the takes from one.
      const params = { path: { enrollment_id: id, take: take + 1 } };
      const reply = await must(
        api.PUT('/enrollments/{enrollment_id}/voice/{take}', { params, ...body }),
      );
      return reply.analysis ?? null;
    }
    if (phase === 'voice') {
      const params = { path: { enrollment_id: id } };
      const reply = await must(api.POST('/enrollments/{enrollment_id}/voice', { params, ...body }));
      return reply.analysis ?? null;
    }
    if (question !== undefined) {
      const path = '/enrollments/{enrollment_id}/answers/{question_id}';
      const params = { path: { enrollment_id: id, question_id: question.id } };
      const reply = await must(
        replace ? api.PUT(path, { params, ...body }) : api.POST(path, { params, ...body }),
      );
      return reply.analysis ?? null;
    }
    return null;
  };

  /** Sends the clip of the step on the screen, so that the server has it only once. */
  const upload = async (id: string, audio: Blob): Promise<ClipAnalysis | null> => {
    if (current === unsure) {
      // Replacing comes first: a take sent as new could be counted twice, and not be removed.
      try {
        return await send(id, audio, true);
      } catch (thrown) {
        if (!isClipMissing(failureOf(thrown))) {
          throw thrown;
        }
      }
    }
    try {
      return await send(id, audio, alreadySent);
    } catch (thrown) {
      if (!alreadySent && isReplyLost(failureOf(thrown))) {
        advance({ unsure: current });
      }
      throw thrown;
    }
  };

  /** Shows what comes after a recording the server has; after the last one there is the end. */
  const leaveRecording = async (id: string) => {
    if (phase === 'questions') {
      advance({ answer: answer + 1 });
    } else if (take + 1 === minTakes && questions.length > 0) {
      advance({ take: take + 1, phase: 'ready' });
    } else {
      advance({ take: take + 1 });
    }
    if (current + 1 === minTakes + questions.length) {
      await finish(id);
    }
  };

  const start = (typed: string) => {
    const name = typed.trim();
    if (name === '') {
      setError('enrollment.error.invalid_name');
      return;
    }
    if (enrollmentId !== null && name === progress.name && language === progress.language) {
      // Back from the first recording without changing anything: what was sent is still good.
      setError(null);
      advance({ phase: 'voice', take: 0 });
      return;
    }
    void run(async () => {
      const data = await must(api.POST('/enrollments', { body: { name, language } }));
      setProgress({
        ...initialProgress,
        phase: 'voice',
        enrollmentId: data.enrollment_id,
        name,
        language,
        questions: data.questions,
        minTakes: data.min_name_takes,
        maxClipSeconds: data.max_clip_s,
      });
    });
  };

  const next = () => {
    if (enrollmentId === null) {
      return;
    }
    if (phase === 'ready') {
      advance({ phase: 'questions' });
    } else if (finishFailed) {
      void run(() => finish(enrollmentId));
    } else if (clip !== null) {
      void run(async () => {
        const analysis = await upload(enrollmentId, clip);
        // Replacing a clip leaves the ones sent after it where they are.
        const nowSent = Math.max(sent, current + 1);
        const step = phase === 'voice' ? 'take' : 'question';
        const number = (phase === 'voice' ? take : answer) + 1;
        const others = clips.filter((other) => other.step !== step || other.number !== number);
        advance({
          sent: nowSent,
          clip: null,
          kept: { ...kept, [current]: clip },
          clips: [...others, { step, number, clip, analysis }],
        });
        await leaveRecording(enrollmentId);
      });
    } else if (alreadySent) {
      void run(() => leaveRecording(enrollmentId));
    }
  };

  const back = () => {
    setError(null);
    let previous: Partial<Progress> = { phase: 'name' };
    if (phase === 'questions') {
      previous = answer > 0 ? { answer: answer - 1 } : { phase: 'ready' };
    } else if (phase === 'ready') {
      previous = { phase: 'voice', take: minTakes - 1 };
    } else if (take > 0) {
      previous = { take: take - 1 };
    }
    advance({ ...previous, clip: null, finishFailed: false });
  };

  return {
    phase,
    questions,
    minTakes,
    maxClipSeconds: progress.maxClipSeconds,
    take,
    answer,
    clips,
    finishFailed,
    confirmed,
    busy,
    error,
    atRest: phase === 'name' && !busy,
    total: minTakes + questions.length,
    completed: sent,
    current,
    canRecord: recording,
    playable: recording ? (clip ?? kept[current] ?? null) : null,
    canGoOn: !busy && (phase === 'ready' || finishFailed || alreadySent || clip !== null),
    start,
    next,
    back,
    setClip: (recorded) => advance({ clip: recorded }),
    clearError: () => setError(null),
    reset: () => {
      setProgress(initialProgress);
      setError(null);
    },
  };
}
