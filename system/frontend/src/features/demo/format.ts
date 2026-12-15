/**
 * Turns demo scores and templates into strings of the current language.
 */
import type { Language } from '../../i18n/languages.ts';

/** Decimal places shown for scores and thresholds, all in [0, 1]. */
const scoreDecimals = 2;

/**
 * Writes a score or a threshold the way the language writes decimals.
 *
 * @param value - Score or threshold, in [0, 1].
 * @param language - Language of the interface, e.g. `it` writes `0,82`.
 * @returns The value with two decimal places.
 */
export function formatScore(value: number, language: Language): string {
  return new Intl.NumberFormat(language, {
    minimumFractionDigits: scoreDecimals,
    maximumFractionDigits: scoreDecimals,
  }).format(value);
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
