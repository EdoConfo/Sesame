import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from '../../api/client.ts';
import { enMessages } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import type { DemoDetails } from './checks.ts';
import { DemoPanel } from './index.ts';

// Node.js refuses relative addresses outside a page, so the tests give the client a full one.
const backendUrl = 'http://127.0.0.1:8000/api';

const details: DemoDetails = {
  answers_asked: 2,
  answers_ok: 1,
  digits_ok: true,
  duress: false,
  fused: 0.42,
  spoof: 0.04,
  spoof_threshold: 0.5,
  stress: 0.21,
  stress_threshold: 0.5,
  t_final: 0.55,
  t_voice: 0.5,
  voice: 0.82,
};

const settings = {
  asr_engine: 'faster_whisper',
  available_engines: ['faster_whisper'],
  demo_mode: true,
  profile: 'fake',
  thresholds: { t_final: 0.55, t_high: 0.7, t_low: 0.35, t_voice: 0.5 },
};

/**
 * Replaces `fetch` with a backend answering the runtime options.
 *
 * @param status - Status of the reply; anything but 200 makes the thresholds unreadable.
 */
function stubSettings(status = 200) {
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(() => Promise.resolve(Response.json(settings, { status }))),
  );
}

function renderPanel() {
  render(
    <I18nProvider>
      <DemoPanel client={createApiClient(backendUrl)} details={details} />
    </I18nProvider>,
  );
}

/**
 * Reads the value shown next to a name of the panel.
 *
 * @param key - Dictionary key of the name.
 * @returns The text of its value.
 */
function valueOf(key: keyof typeof enMessages): string | null {
  const term = screen.getByText(enMessages[key], { selector: 'dt' });
  return term.nextElementSibling?.textContent ?? null;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('DemoPanel', () => {
  it('shows every score against its threshold with a mark for each check', async () => {
    stubSettings();
    renderPanel();

    expect(screen.getByRole('heading', { name: enMessages['demo.title'] })).toBeDefined();
    expect(screen.getByText('Questions answered correctly: 1 of 2')).toBeDefined();
    expect(valueOf('demo.voice')).toBe('0.82 (Passed)');
    expect(await screen.findByText(enMessages['demo.tLow'])).toBeDefined();
    expect(valueOf('demo.tLow')).toBe('0.35');
    expect(valueOf('demo.tHigh')).toBe('0.70');
    expect(valueOf('demo.tVoice')).toBe('0.50');
    expect(valueOf('demo.digits')).toBe(enMessages['demo.passed']);
    expect(valueOf('demo.duress')).toBe(enMessages['demo.no']);
    expect(valueOf('demo.spoof')).toBe('0.04 (Passed)');
    expect(valueOf('demo.spoofThreshold')).toBe('0.50');
    expect(valueOf('demo.stress')).toBe('0.21 (Passed)');
    expect(valueOf('demo.stressThreshold')).toBe('0.50');
    expect(valueOf('demo.fused')).toBe('0.42 (Failed)');
    expect(valueOf('demo.tFinal')).toBe('0.55');
  });

  it('shows the other values when the step-up thresholds cannot be read', async () => {
    stubSettings(500);
    renderPanel();

    await vi.waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalled());
    expect(screen.queryByText(enMessages['demo.tLow'])).toBeNull();
    expect(screen.queryByText(enMessages['demo.tHigh'])).toBeNull();
    expect(valueOf('demo.fused')).toBe('0.42 (Failed)');
  });
});
