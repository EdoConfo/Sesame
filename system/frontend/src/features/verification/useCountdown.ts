/**
 * Seconds left before a time limit, updated while the component is shown.
 */
import { useEffect, useState } from 'react';

/** How often the remaining time is recomputed, in milliseconds. */
const tickMilliseconds = 250;

/** Returns the whole seconds left before a moment, rounded up, never below zero. */
function secondsUntil(deadline: number): number {
  return Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
}

/**
 * Counts down to a deadline, which goes on also while the component is not shown.
 *
 * The remaining time is computed from the clock at every tick, rather than by subtracting one per
 * tick, so a throttled background tab still shows the right value when it comes back. The server
 * measures the real limit; this is only what the person sees.
 *
 * @param deadline - When the time ends, in milliseconds since the epoch.
 * @returns Whole seconds left, rounded up, never below zero.
 */
export function useCountdown(deadline: number): number {
  const [remaining, setRemaining] = useState(() => secondsUntil(deadline));

  useEffect(() => {
    const update = () => {
      const left = secondsUntil(deadline);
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
