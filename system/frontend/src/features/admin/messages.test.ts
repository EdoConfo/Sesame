import { describe, expect, it } from 'vitest';
import { errorMessageKey, fill } from './messages.ts';

describe('errorMessageKey', () => {
  it('maps a known error code to its message', () => {
    expect(errorMessageKey({ code: 'engine_unavailable', message: 'x' })).toBe(
      'admin.error.engine_unavailable',
    );
  });

  it.each([{ code: 'clip_silent' }, { detail: [] }, new TypeError('Failed to fetch'), null])(
    'falls back to the generic message: %o',
    (error) => {
      expect(errorMessageKey(error)).toBe('admin.error.generic');
    },
  );
});

describe('fill', () => {
  it('replaces known placeholders and keeps unknown ones', () => {
    expect(fill('Delete {name} {other}?', { name: 'ada lovelace' })).toBe(
      'Delete ada lovelace {other}?',
    );
  });
});
