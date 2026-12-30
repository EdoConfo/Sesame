import { describe, expect, it } from 'vitest';
import { errorMessageKey, fill, isEnrollmentGone } from './messages.ts';

describe('errorMessageKey', () => {
  it.each(['clip_too_short', 'take_not_found', 'answer_not_found'])(
    'maps a known error code to its message: %s',
    (code) => {
      expect(errorMessageKey({ code, message: 'x' })).toBe(`enrollment.error.${code}`);
    },
  );

  it.each([new TypeError('Failed to fetch'), new DOMException('Aborted', 'AbortError')])(
    'shows the connection message when no response arrived: %o',
    (error) => {
      expect(errorMessageKey(error)).toBe('enrollment.error.generic');
    },
  );

  it.each([
    { code: 'engine_unavailable' },
    { detail: [] },
    'Internal Server Error',
    undefined,
    null,
  ])('shows the server error message for a response without a known code: %o', (error) => {
    expect(errorMessageKey(error)).toBe('enrollment.error.internal_error');
  });
});

describe('isEnrollmentGone', () => {
  it('is true only for an enrollment the server no longer knows', () => {
    expect(isEnrollmentGone({ code: 'enrollment_not_found' })).toBe(true);
    expect(isEnrollmentGone({ code: 'clip_silent' })).toBe(false);
  });
});

describe('fill', () => {
  it('replaces known placeholders and keeps unknown ones', () => {
    expect(fill('Step {current} of {total}', { current: '2' })).toBe('Step 2 of {total}');
  });
});
