/**
 * Optional step: a duress answer to one of the assigned questions.
 */
import { useId, useState } from 'react';
import type { components } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';
import { ClipStep } from './ClipStep.tsx';

/** A question assigned to the enrollment, with its text in the enrollment language. */
type AssignedQuestion = components['schemas']['AssignedQuestionResponse'];

/** Props of {@link DuressStep}. */
export interface DuressStepProps {
  /** The assigned questions; the duress answer belongs to one of them. Never empty. */
  readonly questions: readonly AssignedQuestion[];
  /** True while a request runs; the buttons are disabled meanwhile. */
  readonly busy: boolean;
  /**
   * Uploads the duress answer.
   *
   * @param questionId - Question the answer belongs to.
   * @param clip - The recorded answer.
   */
  readonly onRecord: (questionId: string, clip: Blob) => void;
  /** Finishes the enrollment without a duress answer. */
  readonly onSkip: () => void;
}

/**
 * Explains the duress answer, lets the person pick its question, then records it, or skips.
 *
 * At most one duress answer is allowed, and it must differ from the regular answer to the same
 * question, which the backend checks.
 *
 * @param props - Questions, busy flag and actions.
 */
export function DuressStep({ questions, busy, onRecord, onSkip }: DuressStepProps) {
  const { t } = useTranslation();
  const explanationId = useId();
  const groupName = useId();
  const [questionId, setQuestionId] = useState<string>(() => questions[0]?.id ?? '');
  const [recording, setRecording] = useState(false);
  const question = questions.find((candidate) => candidate.id === questionId);

  if (recording && question !== undefined) {
    return (
      <ClipStep
        prompt={<p>{question.text}</p>}
        busy={busy}
        onSubmit={(clip) => onRecord(question.id, clip)}
        onBack={() => setRecording(false)}
      />
    );
  }

  return (
    <section>
      <p id={explanationId}>{t('enrollment.duress.explanation')}</p>
      <fieldset disabled={busy} aria-labelledby={explanationId}>
        {questions.map((candidate) => (
          <label key={candidate.id}>
            <input
              type="radio"
              name={groupName}
              value={candidate.id}
              checked={candidate.id === questionId}
              onChange={() => setQuestionId(candidate.id)}
            />
            {candidate.text}
          </label>
        ))}
      </fieldset>
      <div>
        <button type="button" disabled={busy} onClick={onSkip}>
          {t('enrollment.duress.skip')}
        </button>
        <button
          type="button"
          disabled={busy || question === undefined}
          onClick={() => setRecording(true)}
        >
          {t('enrollment.duress.record')}
        </button>
      </div>
    </section>
  );
}
