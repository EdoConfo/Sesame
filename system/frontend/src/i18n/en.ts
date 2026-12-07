/**
 * English dictionary, the reference for every other language.
 *
 * Its keys define {@link MessageKey}: a key used in the code but missing here, or present here but
 * missing from another dictionary, fails the type check.
 */
export const enMessages = {
  'app.title': 'Sesame',
  'language.label': 'Language',
  'language.en': 'English',
  'language.it': 'Italian',
} as const;

/** Key of a user-facing string. */
export type MessageKey = keyof typeof enMessages;

/** A complete dictionary: one string for every key. */
export type Messages = Readonly<Record<MessageKey, string>>;
