/**
 * The steps of a verification, in the order the person goes through them.
 */

/** Every step, in order. */
export const verificationSteps = ['name', 'questions', 'digits', 'result'] as const;

/** One step of the verification. */
export type VerificationStep = (typeof verificationSteps)[number];

/**
 * Gives the position of a step, counted from one as shown to the person.
 *
 * @param step - The step.
 * @returns Its position, from 1 to the number of steps.
 */
export function stepNumber(step: VerificationStep): number {
  return verificationSteps.indexOf(step) + 1;
}
