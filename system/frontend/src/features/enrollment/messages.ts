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
  'take_not_found',
  'clip_invalid',
  'clip_silent',
  'clip_too_short',
  'unknown_question',
  'answer_exists',
  'answer_not_found',
  'answer_empty',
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
 * shown, since the interface must follow the language chosen by the person. The client throws an
 * `Error`, or a `DOMException` for an aborted request, only when no response arrived; any other
 * value is the body of a response. A body without a known code (an unhandled server failure
 * answers with plain text, or nothing) is therefore reported as a server error, instead of
 * sending the person to check a connection that works.
 *
 * @param error - Error body returned by the client, or whatever a failed request threw.
 * @returns The dictionary key of the message of a known code; otherwise the connection message
 *   when the request itself failed, the server error message when a response arrived.
 */
export function errorMessageKey(error: unknown): MessageKey {
  if (typeof error === 'object' && error !== null && 'code' in error) {
    const { code } = error;
    if (isKnownErrorCode(code)) {
      return `enrollment.error.${code}`;
    }
  }
  return error instanceof Error || error instanceof DOMException
    ? 'enrollment.error.generic'
    : 'enrollment.error.internal_error';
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
 * Tells whether a request failed because a profile is already stored under the same name.
 *
 * @param error - Error body returned by the client, or whatever a failed request threw.
 * @returns True for the `profile_exists` code.
 */
export function isNameTaken(error: unknown): boolean {
  return errorMessageKey(error) === 'enrollment.error.profile_exists';
}

/**
 * Tells whether the server may have accepted a request that failed.
 *
 * @param error - Error body returned by the client, or whatever a failed request threw.
 * @returns True if no response arrived, or if it does not tell why the request failed, as when
 *   something between the page and the server answers in its place.
 */
export function isReplyLost(error: unknown): boolean {
  const key = errorMessageKey(error);
  return key === 'enrollment.error.generic' || key === 'enrollment.error.internal_error';
}

/**
 * Tells whether a clip could not be replaced because the server never received the old one.
 *
 * @param error - Error body returned by the client, or whatever a failed request threw.
 * @returns True for the `take_not_found` and `answer_not_found` codes.
 */
export function isClipMissing(error: unknown): boolean {
  const key = errorMessageKey(error);
  return key === 'enrollment.error.take_not_found' || key === 'enrollment.error.answer_not_found';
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
