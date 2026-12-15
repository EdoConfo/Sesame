import { describe, expect, it } from 'vitest';
import { fill, formatScore } from './format.ts';

describe('formatScore', () => {
  it('shows two decimal places', () => {
    expect(formatScore(0.5, 'en')).toBe('0.50');
    expect(formatScore(0.876, 'en')).toBe('0.88');
  });

  it('writes decimals the way the language does', () => {
    expect(formatScore(0.82, 'it')).toBe('0,82');
  });
});

describe('fill', () => {
  it('replaces known placeholders and leaves unknown ones', () => {
    expect(fill('{correct} of {asked} {other}', { correct: '1', asked: '2' })).toBe(
      '1 of 2 {other}',
    );
  });
});
