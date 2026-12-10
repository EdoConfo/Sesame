/**
 * Progress indicator: the list of verification steps with the current one marked.
 */
import { useTranslation } from '../../i18n/context.ts';
import { fill } from './messages.ts';
import { stepNumber, verificationSteps, type VerificationStep } from './steps.ts';

/** Props of {@link StepProgress}. */
export interface StepProgressProps {
  /** The step the person is on. */
  readonly current: VerificationStep;
}

/**
 * Shows "Step n of m" and every step by name, so the person knows how much is left.
 *
 * @param props - The current step.
 */
export function StepProgress({ current }: StepProgressProps) {
  const { t } = useTranslation();
  return (
    <nav>
      <p>
        {fill(t('verification.progress'), {
          current: stepNumber(current).toString(),
          total: verificationSteps.length.toString(),
        })}
      </p>
      <ol>
        {verificationSteps.map((step) => (
          <li key={step} aria-current={step === current ? 'step' : undefined}>
            {t(`verification.step.${step}`)}
          </li>
        ))}
      </ol>
    </nav>
  );
}
