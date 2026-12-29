/**
 * Still version of the logo, to copy it out of the app.
 */
import { face, HOLE, RING, SEEDS } from '../components/Door/geometry.ts';

/** Share of ink in the wall of the vault, seen between the ring and the leaves. */
const wallShare = 0.16;

/** Mixes two colours; `share` is how much of the first one there is, in [0, 1]. */
function mix(first: string, second: string, share: number): string {
  const channels = [1, 3, 5].map((start) => {
    const [a, b] = [first, second].map((code) => parseInt(code.slice(start, start + 2), 16));
    const value = Math.round((a ?? 0) * share + (b ?? 0) * (1 - share));
    return value.toString(16).padStart(2, '0');
  });
  return `#${channels.join('')}`;
}

/**
 * Draws the logo, with the shape in use, as the text of an SVG file.
 *
 * @param size - Width and height, in pixels.
 * @param ink - Colour of the ring and of the leaves, as `#RRGGBB`.
 * @param surface - Colour behind the logo, as `#RRGGBB`.
 */
export function logoSvg(size: number, ink: string, surface: string): string {
  // Colours are attributes, not classes: the copied file must work without the style sheet.
  const leaves = (face('L', 'logo-l') + face('R', 'logo-r'))
    .replaceAll('class="door-cut door-face"', `fill="${ink}"`)
    .replaceAll('class="door-cut door-line"', `fill="none" stroke="${surface}"`)
    .replaceAll('class="door-cut door-line-in"', `fill="none" stroke="${ink}"`)
    .replaceAll('class="door-line"', `fill="none" stroke="${surface}"`)
    .replaceAll('class="door-dot"', `fill="${surface}"`)
    .replace(/ class="[^"]*"/g, '');
  const wall = mix(ink, surface, wallShare);
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="-104 -104 208 208" width="${size}" height="${size}"><circle r="${RING}" fill="${ink}"/><circle r="${HOLE}" fill="${wall}"/><circle r="${SEEDS}" fill="${surface}"/>${leaves}</svg>`;
}
