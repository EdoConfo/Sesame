/**
 * Shapes of the vault door, as SVG paths centred on the origin.
 */
import { look } from './look.ts';

/** One of the two leaves: left or right. */
export type Side = 'L' | 'R';

/** Radius of the leaves. */
export const R = 81;

/** Width of the cut between the two leaves. */
export const GAP = 6;

/** Side of the square the door is drawn in, larger than the ring to leave room for the voice. */
export const BOX = 260;

/** Outer radius of the ring. */
export const RING = 100;

/** Inner radius of the ring. */
export const HOLE = 87;

/** Radius of the closed leaves as they are seen, without half of the cut. */
export const SEEDS = R - GAP / 2;

/** Returns the S from the bottom to the top; `straight` turns it into a line, from 0 to 1. */
function curve(straight: number): string {
  const rx = (look.bend * R) / 2;
  if (straight <= 0) {
    return `A${rx} ${R / 2} 0 0 0 0 0A${rx} ${R / 2} 0 0 1 0 ${-R}`;
  }
  // The tangent at the centre tilts towards vertical, so the halves never meet in a tight kink.
  const w = (4 / 3) * rx * (1 - straight);
  const v = (straight * R) / 3;
  return `C${w} ${R - v} ${w} ${v} 0 0C${-w} ${-v} ${-w} ${v - R} 0 ${-R}`;
}

/**
 * Returns the outline of one leaf.
 *
 * @param side - The leaf to draw.
 * @param straight - How much the S is straightened into a vertical cut, in [0, 1].
 */
export function leafPath(side: Side, straight = 0): string {
  return `M0 ${-R}A${R} ${R} 0 0 ${side === 'L' ? 0 : 1} 0 ${R}${curve(straight)}Z`;
}

/** Returns the decoration of one leaf, drawn in the colours of the page and of the leaf. */
function decoration(side: Side): string {
  if (look.deco === 'none') {
    return '';
  }
  if (look.deco === 'inlay') {
    const d = leafPath(side);
    return `<path class="door-cut door-line" d="${d}" stroke-width="18"/><path class="door-cut door-line-in" d="${d}" stroke-width="14"/>`;
  }
  // The round decorations sit in the wide half of the leaf, clear of its edge.
  const r = Math.max(6, Math.min((look.bend * R) / 2, R / 2) - 9);
  const cy = side === 'L' ? R / 2 : -R / 2;
  if (look.deco === 'dots') {
    return `<circle class="door-dot" cy="${cy}" r="${r * 0.26}"/>`;
  }
  return `<g transform="translate(0 ${cy})"><g class="door-dial"><circle class="door-line" r="${r * 0.7}" stroke-width="2"/><circle class="door-dot" cy="${-r * 0.7}" r="4"/></g></g>`;
}

/**
 * Returns the front of one leaf: its shape minus half of the cut, with the decoration inside.
 *
 * @param side - The leaf to draw.
 * @param id - Prefix of the identifiers in the drawing, unique in the page.
 */
export function face(side: Side, id: string): string {
  const d = leafPath(side);
  return `<defs><mask id="${id}m" maskUnits="userSpaceOnUse" x="-140" y="-140" width="280" height="280"><path class="door-cut" d="${d}" fill="#fff" stroke="#000" stroke-width="${GAP}" stroke-linejoin="round"/></mask><clipPath id="${id}k"><path class="door-cut" d="${d}"/></clipPath></defs>
<g transform="rotate(${look.rotation})"><g mask="url(#${id}m)"><path class="door-cut door-face" d="${d}"/><g class="door-deco" clip-path="url(#${id}k)">${decoration(side)}</g></g></g>`;
}
