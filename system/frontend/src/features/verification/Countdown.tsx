/**
 * Visible countdown of the time left to answer a question or repeat the digits.
 */
import { useTranslation } from '../../i18n/context.ts';
import { fill } from './messages.ts';
import { useCountdown } from './useCountdown.ts';

/** Props of {@link Countdown}. */
export interface CountdownProps {
  /** When the time ends, in milliseconds since the epoch. */
  readonly deadline: number;
}

/**
 * Shows the seconds left, so the person knows how long they have.
 *
 * Reaching zero changes nothing else: a late clip is still sent and the server counts it as
 * wrong, so the screen does not reveal anything before the final decision.
 *
 * @param props - The end of the time limit.
 */
export function Countdown({ deadline }: CountdownProps) {
  const { t } = useTranslation();
  const remaining = useCountdown(deadline);
  return <p role="timer">{fill(t('verification.countdown'), { seconds: remaining.toString() })}</p>;
}
