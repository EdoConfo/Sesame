import { describe, expect, it } from 'vitest';
import { errorMessageKey, fill, isSessionOver } from './messages.ts';

describe('errorMessageKey', () => {
  it('maps a known error code to its message', () => {
    expect(errorMessageKey({ code: 'name_locked', message: 'x' })).toBe(
      'verification.error.name_locked',
    );
  });

  it.each([{ code: 'profile_exists' }, { detail: [] }, new TypeError('Failed to fetch'), null])(
    'falls back to the generic message: %o',
    (error) => {
      expect(errorMessageKey(error)).toBe('verification.error.generic');
    },
  );
});

describe('isSessionOver', () => {
  it.each(['session_not_found', 'session_expired', 'step_out_of_order'])(
    'is true for %s',
    (code) => {
      expect(isSessionOver({ code })).toBe(true);
    },
  );

  it.each([{ code: 'clip_silent' }, { code: 'name_locked' }, { code: 'unknown' }, null])(
    'is false for %o',
    (error) => {
      expect(isSessionOver(error)).toBe(false);
    },
  );
});

describe('fill', () => {
  it('replaces known placeholders and keeps unknown ones', () => {
    expect(fill('{seconds} of {total}', { seconds: '9' })).toBe('9 of {total}');
  });
});
