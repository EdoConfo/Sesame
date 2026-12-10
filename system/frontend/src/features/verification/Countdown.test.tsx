import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { Countdown } from './Countdown.tsx';

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

function renderCountdown(seconds: number) {
  render(
    <I18nProvider>
      <Countdown seconds={seconds} />
    </I18nProvider>,
  );
}

describe('Countdown', () => {
  it('starts from the whole time limit', () => {
    renderCountdown(20);

    expect(screen.getByRole('timer').textContent).toBe('20 seconds left');
  });

  it('counts down as time passes', () => {
    renderCountdown(20);

    act(() => {
      vi.advanceTimersByTime(5000);
    });

    expect(screen.getByRole('timer').textContent).toBe('15 seconds left');
  });

  it('stops at zero', () => {
    renderCountdown(3);

    act(() => {
      vi.advanceTimersByTime(10000);
    });

    expect(screen.getByRole('timer').textContent).toBe('0 seconds left');
  });
});
