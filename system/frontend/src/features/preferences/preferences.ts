/**
 * Keeps in the browser the choices of the person using it, besides the language.
 */

/** Colours of the page: the drawer always takes the opposite ones. */
export type Theme = 'light' | 'dark';

/** Interface shown: a user finds only their own choices, an admin also the admin panel. */
export type Role = 'user' | 'admin';

/** Local storage keys holding the choices. */
export const preferenceKeys = {
  theme: 'sesame.theme',
  opening: 'sesame.opening',
  role: 'sesame.role',
} as const;

function save(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Not remembering the choice is acceptable: it still holds until the page is closed.
  }
}

function load(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    // Storage can be disabled (private browsing, strict settings): fall back to the defaults.
    return null;
  }
}

/** Returns the theme on screen. */
export function currentTheme(): Theme {
  return document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
}

/**
 * Shows a theme and remembers it for the next visits.
 *
 * @param theme - The theme to show.
 */
export function chooseTheme(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  save(preferenceKeys.theme, theme);
}

/** Shows the theme chosen on a previous visit, or the light one if there is none. */
export function restoreTheme(): void {
  const stored = load(preferenceKeys.theme);
  document.documentElement.dataset.theme = stored === 'dark' ? 'dark' : 'light';
}

/** Tells whether the vault door plays its opening animation; it does unless it was turned off. */
export function wantsOpening(): boolean {
  return load(preferenceKeys.opening) !== 'off';
}

/**
 * Remembers whether the vault door plays its opening animation on the next visits.
 *
 * @param wanted - True to play it.
 */
export function saveOpening(wanted: boolean): void {
  save(preferenceKeys.opening, wanted ? 'on' : 'off');
}

/** Returns the interface used last, or the one of the user if there is none. */
export function loadRole(): Role {
  return load(preferenceKeys.role) === 'admin' ? 'admin' : 'user';
}

/**
 * Remembers the interface for the next visits.
 *
 * @param role - The interface to remember.
 */
export function saveRole(role: Role): void {
  save(preferenceKeys.role, role);
}
