/**
 * The steps of an enrollment, in the order the person goes through them.
 */

/** Every step, in order. */
export const enrollmentSteps = ['name', 'voice', 'questions', 'duress', 'done'] as const;

/** One step of the enrollment. */
export type EnrollmentStep = (typeof enrollmentSteps)[number];

/**
 * Gives the position of a step, counted from one as shown to the person.
 *
 * @param step - The step.
 * @returns Its position, from 1 to the number of steps.
 */
export function stepNumber(step: EnrollmentStep): number {
  return enrollmentSteps.indexOf(step) + 1;
}
