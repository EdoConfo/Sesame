/**
 * Visible countdown of the time left to answer a question or repeat the digits.
 */
import { useTranslation } from '../../i18n/context.ts';
import { fill } from './messages.ts';
import { useCountdown } from './useCountdown.ts';

/** Props of {@link Countdown}. */
export interface CountdownProps {
  /** Length of the time limit, in seconds, counted from when the countdown is shown. */
  readonly seconds: number;
}

/**
 * Shows the seconds left, so the person knows how long they have.
 *
 * Reaching zero changes nothing else: a late clip is still sent and the server counts it as
 * wrong, so the screen does not reveal anything before the final decision.
 *
 * @param props - The time limit.
 */
export function Countdown({ seconds }: CountdownProps) {
  const { t } = useTranslation();
  const remaining = useCountdown(seconds);
  return <p role="timer">{fill(t('verification.countdown'), { seconds: remaining.toString() })}</p>;
}
