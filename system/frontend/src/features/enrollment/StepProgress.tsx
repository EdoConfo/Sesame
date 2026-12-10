/**
 * Progress indicator: the list of enrollment steps with the current one marked.
 */
import { useTranslation } from '../../i18n/context.ts';
import { fill } from './messages.ts';
import { enrollmentSteps, stepNumber, type EnrollmentStep } from './steps.ts';

/** Props of {@link StepProgress}. */
export interface StepProgressProps {
  /** The step the person is on. */
  readonly current: EnrollmentStep;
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
        {fill(t('enrollment.progress'), {
          current: stepNumber(current).toString(),
          total: enrollmentSteps.length.toString(),
        })}
      </p>
      <ol>
        {enrollmentSteps.map((step) => (
          <li key={step} aria-current={step === current ? 'step' : undefined}>
            {t(`enrollment.step.${step}`)}
          </li>
        ))}
      </ol>
    </nav>
  );
}
