/**
 * Turns verification API errors and templates into strings of the current language.
 */
import type { MessageKey } from '../../i18n/en.ts';

/** Error codes of the verification endpoints that have their own message in the dictionaries. */
const knownErrorCodes = [
  'invalid_language',
  'session_not_found',
  'step_out_of_order',
  'session_expired',
  'clip_invalid',
  'clip_silent',
  'clip_too_short',
  'name_not_recognized',
  'name_locked',
  'answer_not_recognized',
  'digits_not_recognized',
  'storage_unavailable',
  'internal_error',
] as const;

type KnownErrorCode = (typeof knownErrorCodes)[number];

/** Codes after which the session cannot go on, so the person must start a new one. */
const sessionEndingCodes: readonly KnownErrorCode[] = [
  'session_not_found',
  'session_expired',
  'step_out_of_order',
];

function isKnownErrorCode(code: unknown): code is KnownErrorCode {
  return knownErrorCodes.some((known) => known === code);
}

/**
 * Reads the known error code of a failed request.
 *
 * @param error - Error body returned by the client, or whatever a failed request threw.
 * @returns The code, or null when it is unknown or missing.
 */
function knownErrorCode(error: unknown): KnownErrorCode | null {
  if (typeof error === 'object' && error !== null && 'code' in error) {
    const { code } = error;
    if (isKnownErrorCode(code)) {
      return code;
    }
  }
  return null;
}

/**
 * Picks the message to show for a failed verification request.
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
  const code = knownErrorCode(error);
  if (code !== null) {
    return `verification.error.${code}`;
  }
  return error instanceof Error || error instanceof DOMException
    ? 'verification.error.generic'
    : 'verification.error.internal_error';
}

/**
 * Tells whether a failed request means the session cannot go on.
 *
 * @param error - Error body returned by the client, or whatever a failed request threw.
 * @returns True when the session is unknown, expired or out of order, so a new one is needed.
 */
export function isSessionOver(error: unknown): boolean {
  const code = knownErrorCode(error);
  return code !== null && sessionEndingCodes.includes(code);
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
