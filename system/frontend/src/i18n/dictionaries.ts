/**
 * Dictionaries of every supported language, looked up by language code.
 */
import { enMessages, type Messages } from './en.ts';
import { itMessages } from './it.ts';
import type { Language } from './languages.ts';

/** One complete dictionary per supported language. */
export const dictionaries: Readonly<Record<Language, Messages>> = {
  en: enMessages,
  it: itMessages,
};
