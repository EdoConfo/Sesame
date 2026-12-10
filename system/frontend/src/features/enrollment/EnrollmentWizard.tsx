/**
 * Enrollment screens: name and language, voice takes, questions, optional duress answer, done.
 */
import { useState } from 'react';
import { createApiClient, type ApiClient, type components } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import type { Language } from '../../i18n/languages.ts';
import { ClipStep } from './ClipStep.tsx';
import { DuressStep } from './DuressStep.tsx';
import { errorMessageKey, fill, isEnrollmentGone } from './messages.ts';
import { NameStep } from './NameStep.tsx';
import { StepProgress } from './StepProgress.tsx';
import type { EnrollmentStep } from './steps.ts';
import { clipForm } from './upload.ts';

/** A question assigned to the enrollment, with its text in the enrollment language. */
type AssignedQuestion = components['schemas']['AssignedQuestionResponse'];

/** Props of {@link EnrollmentWizard}. */
export interface EnrollmentWizardProps {
  /** Client for the backend API; the default one sends requests to `/api`. */
  readonly client?: ApiClient;
}

/** The enrollment started on the server, as returned by `POST /enrollments`. */
interface Enrollment {
  readonly id: string;
  readonly questions: readonly AssignedQuestion[];
  /** Recordings of the name needed before going on. */
  readonly minNameTakes: number;
}

/** Where the person is in the enrollment. */
interface Progress {
  readonly step: EnrollmentStep;
  /** Null until the enrollment is started, and again if the server forgets it. */
  readonly enrollment: Enrollment | null;
  /** Recordings of the name accepted so far. */
  readonly nameTakes: number;
  /** Questions answered so far, in the order they were assigned. */
  readonly answered: number;
  /** True when finishing failed, so the person can only try to finish again. */
  readonly finishFailed: boolean;
}

/** Result of a client call: the response body on success, the error body otherwise. */
interface ClientResult<T> {
  readonly data?: T;
  readonly error?: unknown;
}

const initialProgress: Progress = {
  step: 'name',
  enrollment: null,
  nameTakes: 0,
  answered: 0,
  finishFailed: false,
};

/**
 * Guides a new user through the enrollment, one step at a time.
 *
 * Every step waits for the backend to accept the upload before moving on, and shows the
 * translated message of the error code otherwise. When the backend no longer knows the
 * enrollment, the person is sent back to the first step to start again.
 *
 * @param props - Optional client, replaced in tests.
 */
export function EnrollmentWizard({ client }: EnrollmentWizardProps) {
  const { t } = useTranslation();
  // Created once, so every step talks to the same client.
  const [api] = useState<ApiClient>(() => client ?? createApiClient());
  const [progress, setProgress] = useState<Progress>(initialProgress);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<MessageKey | null>(null);
  const { step, enrollment } = progress;

  const fail = (failure: unknown) => {
    setError(errorMessageKey(failure));
    if (isEnrollmentGone(failure)) {
      setProgress(initialProgress);
    }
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

  const start = async (name: string, language: Language) => {
    const data = await run(() => api.POST('/enrollments', { body: { name, language } }));
    if (data !== undefined) {
      setProgress({
        ...initialProgress,
        step: 'voice',
        enrollment: {
          id: data.enrollment_id,
          questions: data.questions,
          minNameTakes: data.min_name_takes,
        },
      });
    }
  };

  const finish = async (current: Enrollment) => {
    const data = await run(() =>
      api.POST('/enrollments/{enrollment_id}/finish', {
        params: { path: { enrollment_id: current.id } },
      }),
    );
    const finished = data !== undefined;
    // Leave the progress alone when it was reset because the server forgot the enrollment.
    setProgress((previous) =>
      previous.enrollment === null
        ? previous
        : { ...previous, step: finished ? 'done' : 'duress', finishFailed: !finished },
    );
  };

  const addNameTake = async (current: Enrollment, clip: Blob) => {
    const data = await run(() =>
      api.POST('/enrollments/{enrollment_id}/voice', {
        params: { path: { enrollment_id: current.id } },
        // Placeholder for the generated types: the serializer sends the Blob (see clipForm).
        body: { audio: '' },
        bodySerializer: () => clipForm(clip),
      }),
    );
    if (data === undefined) {
      return;
    }
    if (data.name_takes < current.minNameTakes) {
      setProgress((previous) => ({ ...previous, nameTakes: data.name_takes }));
    } else if (current.questions.length > 0) {
      setProgress((previous) => ({ ...previous, nameTakes: data.name_takes, step: 'questions' }));
    } else {
      await finish(current);
    }
  };

  const addAnswer = async (
    current: Enrollment,
    questionId: string,
    clip: Blob,
    isDuress: boolean,
  ) => {
    const data = await run(() =>
      api.POST('/enrollments/{enrollment_id}/answers/{question_id}', {
        params: { path: { enrollment_id: current.id, question_id: questionId } },
        // Placeholder for the generated types: the serializer sends the Blob (see clipForm).
        body: { audio: '', is_duress: isDuress },
        bodySerializer: () => clipForm(clip, { is_duress: isDuress }),
      }),
    );
    return data !== undefined;
  };

  const answerQuestion = async (current: Enrollment, question: AssignedQuestion, clip: Blob) => {
    if (await addAnswer(current, question.id, clip, false)) {
      setProgress((previous) => {
        const answered = previous.answered + 1;
        return {
          ...previous,
          answered,
          step: answered < current.questions.length ? 'questions' : 'duress',
        };
      });
    }
  };

  const answerDuress = async (current: Enrollment, questionId: string, clip: Blob) => {
    if (await addAnswer(current, questionId, clip, true)) {
      await finish(current);
    }
  };

  const question = enrollment?.questions[progress.answered];

  return (
    <div>
      <h1>{t('enrollment.title')}</h1>
      <StepProgress current={step} />
      {step === 'name' && (
        <NameStep
          busy={busy}
          onStart={(name, language) => void start(name, language)}
          onInvalidName={() => setError('enrollment.error.invalid_name')}
        />
      )}
      {step === 'voice' && enrollment !== null && (
        <ClipStep
          key={`voice-${progress.nameTakes.toString()}`}
          prompt={
            <>
              <p>{t('enrollment.voice.instructions')}</p>
              <p>
                {fill(t('enrollment.voice.count'), {
                  current: (progress.nameTakes + 1).toString(),
                  required: enrollment.minNameTakes.toString(),
                })}
              </p>
            </>
          }
          busy={busy}
          onSubmit={(clip) => void addNameTake(enrollment, clip)}
        />
      )}
      {step === 'questions' && enrollment !== null && question !== undefined && (
        <ClipStep
          key={`question-${question.id}`}
          prompt={
            <>
              <p>{t('enrollment.questions.instructions')}</p>
              <p>
                {fill(t('enrollment.questions.count'), {
                  current: (progress.answered + 1).toString(),
                  total: enrollment.questions.length.toString(),
                })}
              </p>
              <p>{question.text}</p>
            </>
          }
          busy={busy}
          onSubmit={(clip) => void answerQuestion(enrollment, question, clip)}
        />
      )}
      {step === 'duress' && enrollment !== null && !progress.finishFailed && (
        <DuressStep
          questions={enrollment.questions}
          busy={busy}
          onRecord={(questionId, clip) => void answerDuress(enrollment, questionId, clip)}
          onSkip={() => void finish(enrollment)}
        />
      )}
      {step === 'duress' && enrollment !== null && progress.finishFailed && (
        <button type="button" disabled={busy} onClick={() => void finish(enrollment)}>
          {t('enrollment.retry')}
        </button>
      )}
      {step === 'done' && <p>{t('enrollment.done.confirmation')}</p>}
      {busy && <p role="status">{t('enrollment.loading')}</p>}
      {error !== null && <p role="alert">{t(error)}</p>}
    </div>
  );
}
