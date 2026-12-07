/**
 * Keeps the chosen language in the browser's local storage.
 */
import { defaultLanguage, isLanguage, type Language } from './languages.ts';

/** Local storage key holding the chosen language code. */
export const languageStorageKey = 'sesame.language';

/**
 * Reads the language chosen on a previous visit.
 *
 * @returns The stored language, or the default one if none is stored, the stored value is not a
 *   supported language, or storage is unavailable.
 */
export function loadLanguage(): Language {
  try {
    const stored = window.localStorage.getItem(languageStorageKey);
    return isLanguage(stored) ? stored : defaultLanguage;
  } catch {
    // Storage can be disabled (private browsing, strict settings): fall back to the default.
    return defaultLanguage;
  }
}

/**
 * Remembers the chosen language for the next visits.
 *
 * @param language - The language to remember.
 */
export function saveLanguage(language: Language): void {
  try {
    window.localStorage.setItem(languageStorageKey, language);
  } catch {
    // Not remembering the choice is acceptable: the interface still switches for this visit.
  }
}
