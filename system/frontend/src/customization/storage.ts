/**
 * Applies the chosen colours and logo, and keeps them in the browser.
 */
import {
  choices,
  decorations,
  look,
  ranges,
  setLook,
  type Look,
  type Moment,
  type Range,
} from '../components/Door/look.ts';
import { colourNames, defaultColours, isColour, isReadable, type Colours } from './colours.ts';

/** Local storage keys holding the choices. */
export const customizationKeys = { colours: 'sesame.colours', logo: 'sesame.logo' } as const;

let colours: Colours = defaultColours;

function save(key: string, value: object): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Not remembering the choice is acceptable: it still holds until the page is closed.
  }
}

/** Returns the fields kept under a key, or none if they are missing or cannot be read. */
function load(key: string): Record<string, unknown> {
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(key) ?? '{}');
    return typeof value === 'object' && value !== null ? { ...value } : {};
  } catch {
    return {};
  }
}

function paint(next: Colours): void {
  colours = next;
  for (const name of colourNames) {
    document.documentElement.style.setProperty(`--${name}`, next[name]);
  }
}

/** Returns the colours on screen. */
export function currentColours(): Colours {
  return colours;
}

/**
 * Shows some colours in the whole app and remembers them for the next visits.
 *
 * @param next - The colours to show.
 */
export function chooseColours(next: Colours): void {
  paint(next);
  save(customizationKeys.colours, next);
}

/**
 * Changes the animations or the shape of the logo and remembers them for the next visits.
 *
 * @param change - The settings to change; the others stay as they are.
 */
export function chooseLook(change: Partial<Look>): void {
  setLook(change);
  save(customizationKeys.logo, look);
}

function restoreColours(): void {
  const stored = load(customizationKeys.colours);
  const wanted = { ...defaultColours };
  for (const name of colourNames) {
    const value = stored[name];
    if (isColour(value)) {
      wanted[name] = value.toUpperCase();
    }
  }
  paint(isReadable(wanted) ? wanted : defaultColours);
}

function restoreLook(): void {
  const stored = load(customizationKeys.logo);
  for (const moment of Object.keys(choices) as Moment[]) {
    const value = stored[moment];
    if ((choices[moment] as readonly unknown[]).includes(value)) {
      setLook({ [moment]: value });
    }
  }
  const deco = decorations.find((one) => one === stored.deco);
  if (deco !== undefined) {
    setLook({ deco });
  }
  for (const name of Object.keys(ranges) as Range[]) {
    const value = stored[name];
    const [smallest, largest] = ranges[name];
    if (typeof value === 'number' && value >= smallest && value <= largest) {
      setLook({ [name]: value });
    }
  }
  for (const name of ['solid', 'secondDoor'] as const) {
    const value = stored[name];
    if (typeof value === 'boolean') {
      setLook({ [name]: value });
    }
  }
}

/**
 * Applies what was chosen on a previous visit; wrong values are ignored.
 *
 * Call it before the first screen, or the app would show the usual colours for a moment.
 */
export function restoreCustomization(): void {
  restoreColours();
  restoreLook();
}
