import { describe, expect, it } from 'vitest';
import {
  errorMessageKey,
  fill,
  isClipMissing,
  isEnrollmentGone,
  isNameTaken,
  isReplyLost,
} from './messages.ts';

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

describe('isNameTaken', () => {
  it('is true only when a profile is already stored under the name', () => {
    expect(isNameTaken({ code: 'profile_exists' })).toBe(true);
    expect(isNameTaken({ code: 'invalid_name' })).toBe(false);
  });
});

describe('isReplyLost', () => {
  it('is true unless the server told why it refused the request', () => {
    expect(isReplyLost(new TypeError('Failed to fetch'))).toBe(true);
    expect(isReplyLost('Bad Gateway')).toBe(true);
    expect(isReplyLost({ code: 'clip_silent' })).toBe(false);
  });
});

describe('isClipMissing', () => {
  it('is true only when there is no clip to replace', () => {
    expect(isClipMissing({ code: 'take_not_found' })).toBe(true);
    expect(isClipMissing({ code: 'answer_not_found' })).toBe(true);
    expect(isClipMissing({ code: 'enrollment_not_found' })).toBe(false);
  });
});

describe('fill', () => {
  it('replaces known placeholders and keeps unknown ones', () => {
    expect(fill('Step {current} of {total}', { current: '2' })).toBe('Step 2 of {total}');
  });
});
