/**
 * Drawing of the vault door: layers of SVG that CSS places one behind the other in 3D.
 */
import { BOX, face, HOLE, leafPath, RING, SEEDS, type Side } from './geometry.ts';
import { look } from './look.ts';

const viewBox = `viewBox="${-BOX / 2} ${-BOX / 2} ${BOX} ${BOX}"`;

/** Radius of the bottom of the vault: it is far, so it is drawn larger to reach the leaves. */
const floorRadius = 83;

/** Returns the path between two circles, to fill with the even-odd rule. */
function band(outer: number, inner: number): string {
  return [outer, inner]
    .map((r) => `M${r} 0A${r} ${r} 0 1 0 ${-r} 0A${r} ${r} 0 1 0 ${r} 0Z`)
    .join('');
}

/** Returns the parts that never change; the vault and the leaves are filled in later. */
export function doorMarkup(): string {
  return `<div class="door-world"><svg class="door-layer door-fx" ${viewBox} aria-hidden="true"><path/><path/></svg><div class="door-cavity"></div>
<svg class="door-layer" ${viewBox} aria-hidden="true"><path class="door-shade" fill-rule="evenodd" d="${band(HOLE + 0.5, SEEDS)}"/><path class="door-ring" fill-rule="evenodd" d="${band(RING, HOLE)}"/></svg>
<svg class="door-layer door-over" ${viewBox} aria-hidden="true"><path/></svg>
<div class="door-leaf door-leaf-l"></div><div class="door-leaf door-leaf-r"></div></div>`;
}

/**
 * Returns the inside of the vault: light, check mark and second door.
 *
 * @param width - Width of the door on screen, in pixels.
 * @param id - Prefix of the identifiers in the drawing, unique in the page.
 */
export function cavityMarkup(width: number, id: string): string {
  return `<svg class="door-layer" ${viewBox} style="transform:translateZ(${-width * 0.12}px)" aria-hidden="true">
<defs><clipPath id="${id}c"><circle r="${HOLE}"/></clipPath></defs>
<circle class="door-wall" r="${HOLE}"/><circle class="door-floor" r="${floorRadius}"/><circle class="door-light" r="${floorRadius}"/>
<path class="door-check" pathLength="1" stroke-dasharray="1" stroke-dashoffset="1" d="M-24 2L-8 18L24 -16"/>
<g clip-path="url(#${id}c)"><rect class="door-slide door-slide-l" x="-90" y="-90" width="90" height="180"/><rect class="door-slide door-slide-r" x="-0.5" y="-90" width="90.5" height="180"/></g>${look.secondDoor ? '<circle class="door-groove" r="84"/>' : ''}</svg>`;
}

/**
 * Returns one leaf: a pile of copies that gives it a thickness, its front and a reflection.
 *
 * @param side - The leaf to draw.
 * @param width - Width of the door on screen, in pixels.
 * @param id - Prefix of the identifiers in the drawing, unique in the page.
 */
export function leafMarkup(side: Side, width: number, id: string): string {
  const depth = width * look.depth;
  // Enough copies to look solid, but few on a large door: each one is a layer to compose.
  const copies = look.solid ? Math.max(6, Math.min(14, Math.round(depth / 2.4))) : 0;
  const cut = `d="${leafPath(side)}" transform="rotate(${look.rotation})" mask="url(#${id}m)"`;
  let html = '';
  for (let i = copies; i >= 1; i--) {
    const z = ((-depth * i) / copies).toFixed(2);
    const kind = i === copies ? 'door-face' : 'door-edge';
    html += `<svg class="door-layer door-depth" ${viewBox} style="transform:translateZ(${z}px)" aria-hidden="true"><path class="door-cut ${kind}" ${cut}/></svg>`;
  }
  html += `<svg class="door-layer" ${viewBox} style="transform:translateZ(0.5px)" aria-hidden="true">${face(side, id)}</svg>`;
  html += `<svg class="door-layer" ${viewBox} style="transform:translateZ(1px)" aria-hidden="true"><path class="door-cut door-sheen" opacity="0" ${cut}/></svg>`;
  return html;
}
