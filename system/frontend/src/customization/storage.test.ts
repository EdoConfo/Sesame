import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { defaultLook, look, setLook } from '../components/Door/look.ts';
import { defaultColours } from './colours.ts';
import {
  chooseColours,
  chooseLook,
  currentColours,
  customizationKeys,
  restoreCustomization,
} from './storage.ts';

/** Returns a colour as the style sheet sees it. */
function painted(name: string): string {
  return document.documentElement.style.getPropertyValue(`--${name}`);
}

/** Forgets what is on screen, but not what is stored, as a new visit does. */
function reload() {
  document.documentElement.removeAttribute('style');
  setLook(defaultLook);
  restoreCustomization();
}

beforeEach(() => {
  localStorage.clear();
  reload();
});

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  document.documentElement.removeAttribute('style');
  setLook(defaultLook);
});

describe('restoreCustomization', () => {
  it('uses the usual colours and logo when nothing was chosen', () => {
    expect(currentColours()).toEqual(defaultColours);
    expect(painted('dark')).toBe(defaultColours.dark);
    expect(look).toEqual(defaultLook);
  });

  it('brings back what was chosen', () => {
    const colours = { ...defaultColours, dark: '#0B2E2C', danger: '#AA0000' };
    chooseColours(colours);
    chooseLook({ granted: 'merge', deco: 'dots', bend: 0.6, solid: false, secondDoor: true });
    reload();

    expect(currentColours()).toEqual(colours);
    expect(painted('dark')).toBe('#0B2E2C');
    expect(painted('danger')).toBe('#AA0000');
    expect(look).toEqual({
      ...defaultLook,
      granted: 'merge',
      deco: 'dots',
      bend: 0.6,
      solid: false,
      secondDoor: true,
    });
  });

  it('ignores each wrong value and keeps the others', () => {
    localStorage.setItem(
      customizationKeys.colours,
      JSON.stringify({ light: 'white', dark: 7, accent: '#4fc1b0', other: '#000000' }),
    );
    localStorage.setItem(
      customizationKeys.logo,
      JSON.stringify({
        intro: 'coins',
        granted: 'explode',
        deco: 'stars',
        bend: 9,
        rotation: '45',
        depth: 0.1,
        solid: 'no',
        other: true,
      }),
    );
    reload();

    expect(currentColours()).toEqual({ ...defaultColours, accent: '#4FC1B0' });
    expect(look).toEqual({ ...defaultLook, intro: 'coins', depth: 0.1 });
  });

  it.each(['not json', 'null', '"text"', '[1, 2]'])('ignores %s', (stored) => {
    localStorage.setItem(customizationKeys.colours, stored);
    localStorage.setItem(customizationKeys.logo, stored);
    reload();

    expect(currentColours()).toEqual(defaultColours);
    expect(look).toEqual(defaultLook);
  });

  it('ignores stored colours that could not be read', () => {
    localStorage.setItem(
      customizationKeys.colours,
      JSON.stringify({ light: '#777777', dark: '#666666', accent: '#4FC1B0' }),
    );
    reload();

    expect(currentColours()).toEqual(defaultColours);
  });

  it('works when the storage cannot be used', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('disabled');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('disabled');
    });
    reload();
    chooseColours({ ...defaultColours, accent: '#4FC1B0' });

    expect(painted('accent')).toBe('#4FC1B0');
  });
});
