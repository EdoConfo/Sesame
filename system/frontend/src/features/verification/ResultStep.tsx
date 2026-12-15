/**
 * Last screen: the decision of the verification.
 */
import type { components } from '../../api/client.ts';
import { useTranslation } from '../../i18n/context.ts';

/** Final decision returned by the backend. */
type Outcome = components['schemas']['VerificationResultResponse']['outcome'];

/** Props of {@link ResultStep}. */
export interface ResultStepProps {
  /** The decision of the session. */
  readonly outcome: Outcome;
  /** Goes back to the start, for a new session. */
  readonly onRestart: () => void;
}

/**
 * Shows whether access was granted.
 *
 * An `alarm` is shown exactly as an `accept`: a person forced to authenticate must not let the
 * attacker see that the deliberately wrong answers raised a silent alarm.
 *
 * @param props - The outcome and the restart action.
 */
export function ResultStep({ outcome, onRestart }: ResultStepProps) {
  const { t } = useTranslation();
  const granted = outcome !== 'reject';
  return (
    <section>
      <p>{t(granted ? 'verification.result.accepted' : 'verification.result.rejected')}</p>
      <button type="button" onClick={onRestart}>
        {t('verification.restart')}
      </button>
    </section>
  );
}
