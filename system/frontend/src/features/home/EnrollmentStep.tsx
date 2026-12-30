/**
 * What is written under the door in each step of the enrollment.
 */
import type { RefObject } from 'react';
import { useTranslation } from '../../i18n/context.ts';
import type { MessageKey } from '../../i18n/en.ts';
import { fill } from '../enrollment/index.ts';
import type { EnrollmentControls } from './useEnrollment.ts';

/** Props of {@link EnrollmentStep}. */
export interface EnrollmentStepProps {
  readonly enrollment: EnrollmentControls;
  /** Name and surname as typed so far. */
  readonly name: string;
  readonly onName: (name: string) => void;
  /** The field of the name, which the door gives the focus to. */
  readonly nameField: RefObject<HTMLInputElement | null>;
  /** Leaves the finished enrollment and tries a verification. */
  readonly onTryIt: () => void;
}

/**
 * Shows the form of the name, what to record, the explanation of the questions, or the end.
 *
 * @param props - The enrollment and the name being typed.
 */
export function EnrollmentStep({
  enrollment,
  name,
  onName,
  nameField,
  onTryIt,
}: EnrollmentStepProps) {
  const { t } = useTranslation();
  const { phase, busy, error } = enrollment;
  const count = (key: MessageKey, current: number, total: number) =>
    fill(t(key), { current: current.toString(), total: total.toString() });

  switch (phase) {
    case 'name':
      return (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            enrollment.start(name);
          }}
        >
          {/* A problem takes the place of the instructions, so that nothing moves. */}
          <label htmlFor="enrollment-name">
            {error === null ? t('home.enrollName') : <span role="alert">{t(error)}</span>}
          </label>
          <input
            ref={nameField}
            id="enrollment-name"
            type="text"
            autoComplete="off"
            aria-invalid={error !== null}
            placeholder={t('enrollment.name.label')}
            value={name}
            disabled={busy}
            onChange={(event) => {
              onName(event.target.value);
              enrollment.clearError();
            }}
          />
          <button type="submit" disabled={busy}>
            {t('home.start')}
          </button>
        </form>
      );
    case 'voice': {
      // Past the last recording only while the enrollment is being finished.
      const current = Math.min(enrollment.take + 1, enrollment.minTakes);
      return (
        <>
          <p>{t('enrollment.voice.instructions')}</p>
          <h2 className="home-text">
            {count('enrollment.voice.count', current, enrollment.minTakes)}
          </h2>
        </>
      );
    }
    case 'ready':
      return (
        <>
          <h2 className="home-text">{t('enrollment.step.questions')}</h2>
          <p>{t('enrollment.questions.instructions')}</p>
          <p>{t('enrollment.questions.coercion')}</p>
        </>
      );
    case 'questions': {
      const question = enrollment.questions[enrollment.answer];
      return (
        question !== undefined && (
          <>
            <p>
              {count(
                'enrollment.questions.count',
                enrollment.answer + 1,
                enrollment.questions.length,
              )}
            </p>
            <h2 className="home-text">{question.text}</h2>
          </>
        )
      );
    }
    case 'done':
      return (
        <>
          <h2 className="home-text">
            {t(
              enrollment.confirmed ? 'enrollment.done.confirmation' : 'enrollment.done.unconfirmed',
            )}
          </h2>
          <p>{t('enrollment.questions.coercion')}</p>
          <button type="button" onClick={onTryIt}>
            {t('home.tryIt')}
          </button>
        </>
      );
  }
}
