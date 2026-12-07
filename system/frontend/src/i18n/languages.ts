/**
 * Languages the interface can be shown in.
 *
 * English is the default; Italian is selectable and the choice is kept in the browser.
 */

/** Every supported language, as an ISO 639-1 code. */
export const languages = ['en', 'it'] as const;

/** A supported language code. */
export type Language = (typeof languages)[number];

/** Language used when the person has not chosen one yet. */
export const defaultLanguage: Language = 'en';

/**
 * Tells whether a value is a supported language code.
 *
 * @param value - Any value, for example one read back from storage.
 * @returns True if the value is one of {@link languages}.
 */
export function isLanguage(value: unknown): value is Language {
  return languages.some((language) => language === value);
}
