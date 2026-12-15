/**
 * Choices offered after a demo access to say who was really speaking.
 */
import type { components } from '../../api/client.ts';
import type { MessageKey } from '../../i18n/en.ts';

/** Label accepted by `POST /sessions/{session_id}/label`. */
export type TrueLabel = components['schemas']['LabelRequest']['true_label'];

/** Who the operator can say was speaking, as listed in README › Evaluation. */
export const labelChoices = [
  'genuine',
  'enrolledImpostor',
  'outsideImpostor',
  'replay',
  'clone',
] as const;

/** One of {@link labelChoices}. */
export type LabelChoice = (typeof labelChoices)[number];

/**
 * Label stored for each choice.
 *
 * Another enrolled person and an outsider are both zero-effort impostors for FAR and FRR, so the
 * backend has a single `impostor` label for them; the panel keeps them apart only to make the
 * question easier to answer.
 */
const trueLabels: Readonly<Record<LabelChoice, TrueLabel>> = {
  genuine: 'genuine',
  enrolledImpostor: 'impostor',
  outsideImpostor: 'impostor',
  replay: 'replay',
  clone: 'clone',
};

/**
 * Gives the label to send for a choice.
 *
 * @param choice - What the operator picked.
 * @returns The value of `true_label` for the label endpoint.
 */
export function trueLabelOf(choice: LabelChoice): TrueLabel {
  return trueLabels[choice];
}

/**
 * Gives the dictionary key of a choice.
 *
 * @param choice - One of {@link labelChoices}.
 * @returns The key of its text under `demo.label.*`.
 */
export function labelChoiceKey(choice: LabelChoice): MessageKey {
  return `demo.label.${choice}`;
}
