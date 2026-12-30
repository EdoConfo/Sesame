/**
 * The clips behind the demo analysis: what each one was recorded for and what the system made of it.
 */
import type { components } from '../../api/client.ts';
import type { MessageKey } from '../../i18n/en.ts';
import { fill } from './format.ts';

/** Text heard, scores, thresholds and checks of one clip, returned only in demo mode. */
export type ClipAnalysis = components['schemas']['ClipAnalysisResponse'];

/** A clip taken by the server and the step it was recorded for. */
export interface StepClip {
  /** A `take` is a recording of the name of an enrollment. */
  readonly step: 'name' | 'question' | 'digits' | 'take';
  /** Place among the clips of the same step, counted from one. */
  readonly number: number;
  readonly clip: Blob;
  /** Null when the demo mode was off as the clip was taken. */
  readonly analysis: ClipAnalysis | null;
}

/**
 * Names the step of a clip, e.g. "Question 2".
 *
 * @param clip - The clip.
 * @param t - Translates a dictionary key.
 */
export function clipLabel(
  { step, number }: Pick<StepClip, 'step' | 'number'>,
  t: (key: MessageKey) => string,
): string {
  return fill(t(`demo.clips.${step}`), { number: number.toString() });
}
