/**
 * Settings of the vault door: its animations and its shape are chosen only here.
 */

/** Animations and shape used unless something changes them. */
export const defaultLook = {
  /**
   * Opening animation: `exit` leaves the vault through the two leaves, `exitm` does the same
   * with two half-moons, in `coins` the leaves fly in from the sides.
   */
  intro: 'exit' as 'exit' | 'exitm' | 'coins',
  /** What follows the loudness of the voice while the door listens. */
  speaking: 'wave' as 'wave' | 'bars' | 'ripple' | 'halo' | 'seam',
  /** Movement after the "received" click, while the clip is being checked. */
  checking: 'orbit' as 'orbit' | 'scan' | 'absorb' | 'whirl' | 'pulse' | 'tremble' | 'sway',
  /** How the leaves open after an access. */
  granted: 'swing' as 'swing' | 'slide' | 'spin' | 'merge' | 'mslide',
  /** How the door refuses an access. */
  denied: 'shake' as 'shake' | 'tug' | 'lock',
  /** Whether the leaves have a thickness; without it they are lighter to draw. */
  solid: true,
  /** Whether a second sliding door closes the vault behind the leaves. */
  secondDoor: false,
  /** Curvature of the S between the leaves, from 0.4 to 1. */
  bend: 0.85,
  /** Rotation of the S, in degrees. */
  rotation: 0,
  /** Thickness of the leaves, as a share of the width of the door. */
  depth: 0.08,
  /** Decoration of the leaves. */
  deco: 'none' as 'none' | 'inlay' | 'dots' | 'bezel',
};

/** Animations and shape of the door. */
export type Look = typeof defaultLook;

/** Moments of the door that have more than one animation. */
export type Moment = 'intro' | 'speaking' | 'checking' | 'granted' | 'denied';

/** Every animation available for each moment. */
export const choices: { readonly [M in Moment]: readonly Look[M][] } = {
  intro: ['exit', 'exitm', 'coins'],
  speaking: ['wave', 'bars', 'ripple', 'halo', 'seam'],
  checking: ['orbit', 'scan', 'absorb', 'whirl', 'pulse', 'tremble', 'sway'],
  granted: ['swing', 'slide', 'spin', 'merge', 'mslide'],
  denied: ['shake', 'tug', 'lock'],
};

/** Every decoration available for the leaves. */
export const decorations: readonly Look['deco'][] = ['none', 'inlay', 'dots', 'bezel'];

/** Measures of the shape that can change. */
export type Range = 'bend' | 'rotation' | 'depth';

/** Smallest value, largest value and step of each measure. */
export const ranges: Readonly<Record<Range, readonly [number, number, number]>> = {
  bend: [0.4, 1, 0.01],
  rotation: [-90, 90, 1],
  depth: [0.02, 0.14, 0.005],
};

/** Animations and shape in use; change them only with {@link setLook}. */
export const look: Look = { ...defaultLook };

/** Grows at every change, so that the doors on screen know when to redraw. */
export let lookVersion = 0;

/**
 * Changes the animations or the shape of every door on screen.
 *
 * @param change - The settings to change; the others stay as they are.
 */
export function setLook(change: Partial<Look>): void {
  Object.assign(look, change);
  lookVersion += 1;
}
