import { describe, expect, it } from 'vitest';
import { errorMessageKey, fill, isEnrollmentGone } from './messages.ts';

describe('errorMessageKey', () => {
  it('maps a known error code to its message', () => {
    expect(errorMessageKey({ code: 'clip_too_short', message: 'x' })).toBe(
      'enrollment.error.clip_too_short',
    );
  });

  it.each([{ code: 'engine_unavailable' }, { detail: [] }, new TypeError('Failed to fetch'), null])(
    'falls back to the generic message: %o',
    (error) => {
      expect(errorMessageKey(error)).toBe('enrollment.error.generic');
    },
  );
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
