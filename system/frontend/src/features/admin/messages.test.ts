import { describe, expect, it } from 'vitest';
import { errorMessageKey, fill } from './messages.ts';

describe('errorMessageKey', () => {
  it('maps a known error code to its message', () => {
    expect(errorMessageKey({ code: 'engine_unavailable', message: 'x' })).toBe(
      'admin.error.engine_unavailable',
    );
  });

  it.each([new TypeError('Failed to fetch'), new DOMException('Aborted', 'AbortError')])(
    'shows the connection message when no response arrived: %o',
    (error) => {
      expect(errorMessageKey(error)).toBe('admin.error.generic');
    },
  );

  it.each([{ code: 'clip_silent' }, { detail: [] }, 'Internal Server Error', undefined, null])(
    'shows the server error message for a response without a known code: %o',
    (error) => {
      expect(errorMessageKey(error)).toBe('admin.error.internal_error');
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
