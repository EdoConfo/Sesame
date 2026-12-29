/**
 * Stand-ins for the browser features that the door needs and jsdom does not have, for the tests.
 */
import { vi } from 'vitest';

/** Width given to every element, in pixels: jsdom has no layout, and a door of 0 is not drawn. */
const elementWidth = 300;

/** Options of {@link fakeBrowser}. */
export interface FakeBrowserOptions {
  /** Whether the user asked the system for less motion. */
  readonly reducedMotion?: boolean;
}

/**
 * Installs the missing features and a clock that moves only when the test says so.
 *
 * Call {@link restoreBrowser} after each test that uses it.
 *
 * @param options - Preferences of the user.
 */
export function fakeBrowser({ reducedMotion = false }: FakeBrowserOptions = {}): void {
  vi.useFakeTimers();
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: reducedMotion && query.includes('prefers-reduced-motion'),
  }));
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe(): void {}
      disconnect(): void {}
    },
  );
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(elementWidth);
}

/** Puts back the real clock and removes the stand-ins. */
export function restoreBrowser(): void {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
}
