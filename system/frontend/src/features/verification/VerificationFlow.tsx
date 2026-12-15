/**
 * Verification screens: be alone, name, personal questions, digits, result.
 */
import { useState } from 'react';
import { createApiClient, type ApiClient, type components } from '../../api/client.ts';
import { DemoPanel, LabelForm, type DemoDetails } from '../demo/index.ts';
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import type { Language } from '../../i18n/languages.ts';
import { AloneStep } from './AloneStep.tsx';
import { ClipStep } from './ClipStep.tsx';
import { Countdown } from './Countdown.tsx';
import { errorMessageKey, fill, isSessionOver } from './messages.ts';
import { ResultStep } from './ResultStep.tsx';
import { StepProgress } from './StepProgress.tsx';
import type { VerificationStep } from './steps.ts';
import { clipForm } from './upload.ts';

/** Final decision returned by the backend. */
type Outcome = components['schemas']['VerificationResultResponse']['outcome'];

/** Props of {@link VerificationFlow}. */
export interface VerificationFlowProps {
  /** Client for the backend API; the default one sends requests to `/api`. */
  readonly client?: ApiClient;
}

/** The session opened on the server, as returned by `POST /sessions`. */
interface Session {
  readonly id: string;
  /** Longest clip accepted by every upload, in seconds. */
  readonly maxClipSeconds: number;
}

/** Something to say before a time limit: a question, or the digits to repeat. */
interface TimedPrompt {
  readonly text: string;
  /** Time allowed, in seconds. */
  readonly timeoutSeconds: number;
}

/** Where the person is in the verification. */
interface Progress {
  /** `alone` is the screen before the session starts, outside the numbered steps. */
  readonly step: 'alone' | VerificationStep;
  /** Null until the session is started, and again once the server ends it. */
  readonly session: Session | null;
  /** Questions answered so far; it keys each answer screen so its recorder starts empty. */
  readonly answered: number;
  /** Question being answered; null on the questions step when fetching it failed. */
  readonly question: TimedPrompt | null;
  /** Digits to repeat; null on the digits step when fetching them failed. */
  readonly challenge: TimedPrompt | null;
  /** Decision of the session, once the digits are sent. */
  readonly outcome: Outcome | null;
  /** Scores, thresholds and checks behind the decision; null unless demo mode is on. */
  readonly demo: DemoDetails | null;
}

/** Result of a client call: the response body on success, the error body otherwise. */
interface ClientResult<T> {
  readonly data?: T;
  readonly error?: unknown;
}

const initialProgress: Progress = {
  step: 'alone',
  session: null,
  answered: 0,
  question: null,
  challenge: null,
  outcome: null,
  demo: null,
};

/**
 * Guides a user through a verification, one step at a time.
 *
 * Uploads never reveal whether a step went well: the server answers the same way, and the screen
 * only moves on, until the single decision at the end. A refused clip keeps the person on the
 * same step with the translated error; when the session can no longer go on, the person is sent
 * back to the start. In demo mode the result screen also shows the scores behind the decision and
 * asks who was really speaking.
 *
 * @param props - Optional client, replaced in tests.
 */
export function VerificationFlow({ client }: VerificationFlowProps) {
  const { t } = useTranslation();
  // Created once, so every step talks to the same client.
  const [api] = useState<ApiClient>(() => client ?? createApiClient());
  const [progress, setProgress] = useState<Progress>(initialProgress);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<MessageKey | null>(null);
  const { step, session } = progress;

  const fail = (failure: unknown) => {
    setError(errorMessageKey(failure));
    if (isSessionOver(failure)) {
      setProgress(initialProgress);
    }
  };

  /**
   * Updates the progress of a session, unless it was reset meanwhile.
   *
   * @param current - Session the update belongs to.
   * @param update - Builds the new progress from the previous one.
   */
  const advance = (current: Session, update: (previous: Progress) => Progress) => {
    setProgress((previous) => (previous.session?.id === current.id ? update(previous) : previous));
  };

  /**
   * Sends one request, tracking the busy flag and the error to show.
   *
   * @param send - Sends the request through the client.
   * @returns The response body, or undefined when the request failed.
   */
  const run = async <T,>(send: () => Promise<ClientResult<T>>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      const { data, error: failure } = await send();
      if (data !== undefined) {
        return data;
      }
      fail(failure);
    } catch (thrown) {
      // A network failure makes the client throw instead of returning an error body.
      fail(thrown);
    } finally {
      setBusy(false);
    }
    return undefined;
  };

  const start = async (language: Language) => {
    const data = await run(() => api.POST('/sessions', { body: { language } }));
    if (data !== undefined) {
      setProgress({
        ...initialProgress,
        step: 'name',
        session: { id: data.session_id, maxClipSeconds: data.max_clip_s },
      });
    }
  };

  const loadChallenge = async (current: Session) => {
    const data = await run(() =>
      api.GET('/sessions/{session_id}/challenge', {
        params: { path: { session_id: current.id } },
      }),
    );
    const challenge =
      data === undefined ? null : { text: data.digits, timeoutSeconds: data.timeout_s };
    advance(current, (previous) => ({ ...previous, step: 'digits', challenge }));
  };

  const loadQuestion = async (current: Session) => {
    const data = await run(() =>
      api.GET('/sessions/{session_id}/question', {
        params: { path: { session_id: current.id } },
      }),
    );
    if (data?.done === true) {
      await loadChallenge(current);
      return;
    }
    const question =
      data?.question == null
        ? null
        : { text: data.question, timeoutSeconds: data.answer_timeout_s };
    advance(current, (previous) => ({ ...previous, step: 'questions', question }));
  };

  const sendName = async (current: Session, clip: Blob) => {
    const data = await run(() =>
      api.POST('/sessions/{session_id}/name', {
        params: { path: { session_id: current.id } },
        // Placeholder for the generated types: the serializer sends the Blob (see clipForm).
        body: { audio: '' },
        bodySerializer: () => clipForm(clip),
      }),
    );
    if (data !== undefined) {
      await loadQuestion(current);
    }
  };

  const sendAnswer = async (current: Session, clip: Blob) => {
    const data = await run(() =>
      api.POST('/sessions/{session_id}/answer', {
        params: { path: { session_id: current.id } },
        // Placeholder for the generated types: the serializer sends the Blob (see clipForm).
        body: { audio: '' },
        bodySerializer: () => clipForm(clip),
      }),
    );
    if (data !== undefined) {
      advance(current, (previous) => ({
        ...previous,
        answered: previous.answered + 1,
        question: null,
      }));
      await loadQuestion(current);
    }
  };

  const sendDigits = async (current: Session, clip: Blob) => {
    const data = await run(() =>
      api.POST('/sessions/{session_id}/digits', {
        params: { path: { session_id: current.id } },
        // Placeholder for the generated types: the serializer sends the Blob (see clipForm).
        body: { audio: '' },
        bodySerializer: () => clipForm(clip),
      }),
    );
    if (data !== undefined) {
      advance(current, (previous) => ({
        ...previous,
        step: 'result',
        outcome: data.outcome,
        demo: data.demo ?? null,
      }));
    }
  };

  const restart = () => {
    setError(null);
    setProgress(initialProgress);
  };

  const retryButton = (onRetry: () => void) => (
    <button type="button" disabled={busy} onClick={onRetry}>
      {t('verification.retry')}
    </button>
  );

  return (
    <div>
      <h1>{t('verification.title')}</h1>
      {step !== 'alone' && <StepProgress current={step} />}
      {step === 'alone' && <AloneStep busy={busy} onStart={(language) => void start(language)} />}
      {step === 'name' && session !== null && (
        <ClipStep
          key="name"
          prompt={<p>{t('verification.name.instructions')}</p>}
          maxClipSeconds={session.maxClipSeconds}
          busy={busy}
          onSubmit={(clip) => void sendName(session, clip)}
        />
      )}
      {step === 'questions' && session !== null && progress.question !== null && (
        <ClipStep
          key={`question-${progress.answered.toString()}`}
          prompt={
            <>
              <p>{t('verification.questions.instructions')}</p>
              <p>{progress.question.text}</p>
              <Countdown seconds={progress.question.timeoutSeconds} />
            </>
          }
          maxClipSeconds={session.maxClipSeconds}
          busy={busy}
          onSubmit={(clip) => void sendAnswer(session, clip)}
        />
      )}
      {step === 'questions' &&
        session !== null &&
        progress.question === null &&
        retryButton(() => void loadQuestion(session))}
      {step === 'digits' && session !== null && progress.challenge !== null && (
        <ClipStep
          key="digits"
          prompt={
            <>
              <p>{t('verification.digits.instructions')}</p>
              <p>{fill(t('verification.digits.sequence'), { digits: progress.challenge.text })}</p>
              <Countdown seconds={progress.challenge.timeoutSeconds} />
            </>
          }
          maxClipSeconds={session.maxClipSeconds}
          busy={busy}
          onSubmit={(clip) => void sendDigits(session, clip)}
        />
      )}
      {step === 'digits' &&
        session !== null &&
        progress.challenge === null &&
        retryButton(() => void loadChallenge(session))}
      {step === 'result' && progress.outcome !== null && (
        <ResultStep outcome={progress.outcome} onRestart={restart} />
      )}
      {step === 'result' && session !== null && progress.demo !== null && (
        <>
          <DemoPanel client={api} details={progress.demo} />
          <LabelForm key={session.id} client={api} sessionId={session.id} />
        </>
      )}
      {busy && <p role="status">{t('verification.loading')}</p>}
      {error !== null && <p role="alert">{t(error)}</p>}
    </div>
  );
}
