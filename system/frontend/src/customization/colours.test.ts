import { describe, expect, it } from 'vitest';
import {
  colourNames,
  contrast,
  defaultColours,
  goodContrast,
  isColour,
  isReadable,
  presets,
} from './colours.ts';

describe('contrast', () => {
  it('goes from 1 to 21, whatever the order', () => {
    expect(contrast('#FFFFFF', '#FFFFFF')).toBe(1);
    expect(contrast('#000000', '#FFFFFF')).toBeCloseTo(21);
    expect(contrast('#FFFFFF', '#000000')).toBeCloseTo(21);
  });

  it('matches a known value of WCAG', () => {
    // The lightest grey that still reaches AA on white.
    expect(contrast('#767676', '#FFFFFF')).toBeCloseTo(4.54, 2);
  });
});

describe('colours', () => {
  it('accepts only codes of six digits', () => {
    expect(['#0B1845', '#fecb3b'].every(isColour)).toBe(true);
    expect(['0B1845', '#FFF', '#GGGGGG', '#0B18455', 'red', '', 7, null].some(isColour)).toBe(
      false,
    );
  });

  it('are readable in every ready palette', () => {
    expect(presets).toHaveLength(6);
    for (const { colours } of presets) {
      expect(contrast(colours.light, colours.dark)).toBeGreaterThan(goodContrast);
    }
  });

  it('are not readable when light and dark are too similar', () => {
    expect(isReadable(defaultColours)).toBe(true);
    expect(isReadable({ ...defaultColours, dark: '#AAAAAA' })).toBe(false);
  });

  it('are listed in the order they are shown', () => {
    expect(colourNames).toEqual(['light', 'dark', 'accent', 'danger']);
  });
});
