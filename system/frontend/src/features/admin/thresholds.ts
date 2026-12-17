/**
 * Checks the thresholds typed in the admin panel before they are sent to the backend.
 */
import type { components } from '../../api/client.ts';
import type { MessageKey } from '../../i18n/en.ts';

/** Thresholds as the backend returns them. */
export type Thresholds = components['schemas']['ThresholdsResponse'];

/** Text of each threshold field, as typed by the person. */
export type ThresholdInputs = Readonly<Record<keyof Thresholds, string>>;

/** Result of {@link validateThresholds}: the values to send, or why they cannot be sent. */
export type ThresholdValidation =
  | { readonly ok: true; readonly thresholds: Thresholds }
  | { readonly ok: false; readonly error: MessageKey };

/**
 * Reads a typed threshold.
 *
 * @param text - Content of the field.
 * @returns The number, or null when the field is empty or not a finite number.
 */
function parseThreshold(text: string): number | null {
  const trimmed = text.trim();
  if (trimmed === '') {
    return null;
  }
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null;
}

/**
 * Validates the typed thresholds with the same rules as the backend.
 *
 * Checking here gives the person an immediate, translated message instead of a round trip; the
 * backend still checks again, since it is the one that applies the values.
 *
 * @param inputs - Text of the `t_low`, `t_high`, `t_final` and `t_voice` fields.
 * @returns The parsed thresholds when every value is a finite number, `t_low <= t_high` and
 *   `t_voice` is in (0, 1], otherwise the dictionary key of the problem.
 */
export function validateThresholds(inputs: ThresholdInputs): ThresholdValidation {
  const tLow = parseThreshold(inputs.t_low);
  const tHigh = parseThreshold(inputs.t_high);
  const tFinal = parseThreshold(inputs.t_final);
  const tVoice = parseThreshold(inputs.t_voice);
  if (tLow === null || tHigh === null || tFinal === null || tVoice === null) {
    return { ok: false, error: 'admin.thresholds.required' };
  }
  if (tLow > tHigh) {
    return { ok: false, error: 'admin.thresholds.lowAboveHigh' };
  }
  // A voice threshold of 0 would accept any voice, so the backend refuses it as well.
  if (tVoice <= 0 || tVoice > 1) {
    return { ok: false, error: 'admin.thresholds.voiceOutOfRange' };
  }
  return {
    ok: true,
    thresholds: { t_low: tLow, t_high: tHigh, t_final: tFinal, t_voice: tVoice },
  };
}

/**
 * Shows thresholds in the fields of the form.
 *
 * @param thresholds - Values returned by the backend.
 * @returns The text of each field.
 */
export function thresholdsToInputs(thresholds: Thresholds): ThresholdInputs {
  return {
    t_low: thresholds.t_low.toString(),
    t_high: thresholds.t_high.toString(),
    t_final: thresholds.t_final.toString(),
    t_voice: thresholds.t_voice.toString(),
  };
}
