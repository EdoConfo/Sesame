/**
 * The four colours of the app, the ready palettes and the contrast between two colours.
 */

/** Colours of the app before anything is chosen, the same as in `styles.css`. */
export const defaultColours = {
  light: '#EBEAE6',
  dark: '#0B1845',
  accent: '#FECB3B',
  danger: '#D64545',
};

/** Code of each colour, as `#RRGGBB`. */
export type Colours = typeof defaultColours;

/** Name of a colour, which is also the one of its variable in the style sheet. */
export type ColourName = keyof Colours;

/** Names of the colours, in the order they are shown. */
export const colourNames = Object.keys(defaultColours) as ColourName[];

/** A ready palette; the colour of the errors is the same in all of them. */
export interface Preset {
  /** Name of the palette in the texts. */
  readonly id: 'alabaster' | 'teal' | 'terracotta' | 'petrol' | 'plum' | 'report';
  /** Colours that the palette changes. */
  readonly colours: Omit<Colours, 'danger'>;
}

/** Palettes ready to be tried. */
export const presets: readonly Preset[] = [
  { id: 'alabaster', colours: { light: '#EBEAE6', dark: '#0B1845', accent: '#FECB3B' } },
  { id: 'teal', colours: { light: '#E6EFEB', dark: '#0B2E2C', accent: '#4FC1B0' } },
  { id: 'terracotta', colours: { light: '#F4E7DC', dark: '#3A1A12', accent: '#E58A5A' } },
  { id: 'petrol', colours: { light: '#E4ECF2', dark: '#0A2A3C', accent: '#5DB4D6' } },
  { id: 'plum', colours: { light: '#F1E8EE', dark: '#301A33', accent: '#D79AC8' } },
  { id: 'report', colours: { light: '#F1F5F9', dark: '#1B365D', accent: '#0D9488' } },
];

/** Contrast below which the settings themselves could not be read any more, nor put right. */
export const readableContrast = 3;

/** Contrast asked by WCAG AA for normal text. */
export const goodContrast = 4.5;

/** Tells whether a value is the code of a colour, as `#RRGGBB`. */
export function isColour(value: unknown): value is string {
  return typeof value === 'string' && /^#[0-9A-F]{6}$/i.test(value);
}

/** Returns the relative luminance of a colour, in [0, 1], as defined by WCAG 2. */
function luminance(code: string): number {
  const [red = 0, green = 0, blue = 0] = [1, 3, 5]
    .map((start) => parseInt(code.slice(start, start + 2), 16) / 255)
    .map((share) => (share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4));
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

/**
 * Returns the contrast of two colours, in [1, 21], as defined by WCAG 2.
 *
 * @param a - Code of a colour.
 * @param b - Code of the other colour; the order does not matter.
 */
export function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

/** Tells whether the text can be read with these colours. */
export function isReadable({ light, dark }: Colours): boolean {
  return contrast(light, dark) >= readableContrast;
}
