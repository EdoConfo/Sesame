/**
 * Turns enrollment API errors and templates into strings of the current language.
 */
import type { MessageKey } from '../../i18n/en.ts';

/** Error codes of the enrollment endpoints that have their own message in the dictionaries. */
const knownErrorCodes = [
  'invalid_name',
  'invalid_language',
  'profile_exists',
  'storage_unavailable',
  'internal_error',
  'enrollment_not_found',
  'too_many_takes',
  'clip_invalid',
  'clip_silent',
  'clip_too_short',
  'unknown_question',
  'answer_exists',
  'duress_answer_exists',
  'answer_empty',
  'duress_matches_answer',
  'enrollment_incomplete',
] as const;

type KnownErrorCode = (typeof knownErrorCodes)[number];

function isKnownErrorCode(code: unknown): code is KnownErrorCode {
  return knownErrorCodes.some((known) => known === code);
}

/**
 * Picks the message to show for a failed enrollment request.
 *
 * Only the stable `code` of the error body is used: the English `message` of the backend is not
 * shown, since the interface must follow the language chosen by the person.
 *
 * @param error - Error body returned by the client, or whatever a failed request threw.
 * @returns The dictionary key of the message, the generic one when the code is unknown or missing.
 */
export function errorMessageKey(error: unknown): MessageKey {
  if (typeof error === 'object' && error !== null && 'code' in error) {
    const { code } = error;
    if (isKnownErrorCode(code)) {
      return `enrollment.error.${code}`;
    }
  }
  return 'enrollment.error.generic';
}

/**
 * Tells whether a failed request means the enrollment no longer exists on the server.
 *
 * @param error - Error body returned by the client, or whatever a failed request threw.
 * @returns True for the `enrollment_not_found` code, after which the person must start again.
 */
export function isEnrollmentGone(error: unknown): boolean {
  return errorMessageKey(error) === 'enrollment.error.enrollment_not_found';
}

/**
 * Fills `{name}` placeholders of a translated string.
 *
 * @param template - Translated string with placeholders.
 * @param values - Value of each placeholder.
 * @returns The string with every placeholder replaced; unknown placeholders are left as they are.
 */
export function fill(template: string, values: Readonly<Record<string, string>>): string {
  return template.replace(/\{(\w+)\}/g, (placeholder, name: string) => values[name] ?? placeholder);
}
