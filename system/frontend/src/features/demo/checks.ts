/**
 * Tells which checks of a decision passed, from the demo details returned with it.
 */
import type { components } from '../../api/client.ts';

/** Scores, thresholds and checks behind a decision, returned only in demo mode. */
export type DemoDetails = components['schemas']['DemoDetails'];

/** Whether each check of the decision passed. */
export interface CheckResults {
  /** The voice score reached `t_voice`. */
  readonly voice: boolean;
  /** The spoken digits matched the challenge in time. */
  readonly digits: boolean;
  /** The spoof score did not exceed its threshold. */
  readonly spoof: boolean;
  /** The stress score did not exceed its threshold, so it raised no silent alarm. */
  readonly stress: boolean;
  /** The fused score reached `t_final`. */
  readonly fused: boolean;
}

/**
 * Marks each check as passed or failed.
 *
 * The comparisons are the ones of the backend decision (README › Decision only at the end): a
 * score equal to its threshold passes. They only label what the panel shows; the decision itself
 * is always the one returned by the backend.
 *
 * @param details - Demo details of the decision.
 * @returns Whether each check passed.
 */
export function checkResults(details: DemoDetails): CheckResults {
  return {
    voice: details.voice >= details.t_voice,
    digits: details.digits_ok,
    spoof: details.spoof <= details.spoof_threshold,
    stress: details.stress <= details.stress_threshold,
    fused: details.fused >= details.t_final,
  };
}
