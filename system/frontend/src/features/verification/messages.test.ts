import { describe, expect, it } from 'vitest';
import { errorMessageKey, fill, isSessionOver } from './messages.ts';

describe('errorMessageKey', () => {
  it('maps a known error code to its message', () => {
    expect(errorMessageKey({ code: 'name_locked', message: 'x' })).toBe(
      'verification.error.name_locked',
    );
  });

  it.each([new TypeError('Failed to fetch'), new DOMException('Aborted', 'AbortError')])(
    'shows the connection message when no response arrived: %o',
    (error) => {
      expect(errorMessageKey(error)).toBe('verification.error.generic');
    },
  );

  it.each([{ code: 'profile_exists' }, { detail: [] }, 'Internal Server Error', undefined, null])(
    'shows the server error message for a response without a known code: %o',
    (error) => {
      expect(errorMessageKey(error)).toBe('verification.error.internal_error');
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
