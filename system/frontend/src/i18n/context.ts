/**
 * React context giving components the current language and its strings.
 */
import { createContext, useContext } from 'react';
import type { MessageKey } from './en.ts';
import type { Language } from './languages.ts';

/** What {@link useTranslation} gives to components. */
export interface I18nValue {
  /** The language currently shown. */
  readonly language: Language;
  /** Switches the interface to another language and remembers the choice. */
  readonly setLanguage: (language: Language) => void;
  /** Returns the string for a key in the current language. */
  readonly t: (key: MessageKey) => string;
}

/** Context filled by `I18nProvider`; null outside of it. */
export const I18nContext = createContext<I18nValue | null>(null);

/**
 * Gives the current language, a way to change it, and the translation function.
 *
 * @returns The value provided by the nearest `I18nProvider`.
 * @throws Error if the component is not inside an `I18nProvider`.
 */
export function useTranslation(): I18nValue {
  const value = useContext(I18nContext);
  if (value === null) {
    throw new Error('useTranslation must be used inside an I18nProvider.');
  }
  return value;
}
