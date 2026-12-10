/**
 * Seconds left before a time limit, updated while the component is shown.
 */
import { useEffect, useState } from 'react';

/** How often the remaining time is recomputed, in milliseconds. */
const tickMilliseconds = 250;

/**
 * Counts down from a time limit that starts when the component mounts.
 *
 * The remaining time is computed from the clock at every tick, rather than by subtracting one per
 * tick, so a throttled background tab still shows the right value when it comes back. The server
 * measures the real limit; this is only what the person sees.
 *
 * @param totalSeconds - Length of the time limit, in seconds.
 * @returns Whole seconds left, rounded up, never below zero.
 */
export function useCountdown(totalSeconds: number): number {
  const [deadline] = useState(() => Date.now() + totalSeconds * 1000);
  const [remaining, setRemaining] = useState(() => Math.max(0, Math.ceil(totalSeconds)));

  useEffect(() => {
    const update = () => {
      const left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
      setRemaining(left);
      if (left === 0) {
        window.clearInterval(timer);
      }
    };
    const timer = window.setInterval(update, tickMilliseconds);
    return () => window.clearInterval(timer);
  }, [deadline]);

  return remaining;
}
