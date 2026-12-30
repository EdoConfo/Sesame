import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { createRef } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createApiClient, type ApiClient } from '../../api/client.ts';
import { enMessages } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { itMessages } from '../../i18n/it.ts';
import { languageStorageKey } from '../../i18n/storage.ts';
import { AnalysisPanel, type ClipAnalysis, type StepClip } from './index.ts';

const nothing: ClipAnalysis = {
  heard: null,
  voice: null,
  t_low: null,
  t_high: null,
  t_voice: null,
  spoof: null,
  spoof_threshold: null,
  stress: null,
  stress_threshold: null,
  answer_ok: null,
  digits_ok: null,
};

const name: ClipAnalysis = {
  ...nothing,
  heard: 'Ada Lovelace.',
  voice: 0.42,
  t_low: 0.3,
  t_high: 0.6,
  t_voice: 0.5,
  spoof: 0.04,
  spoof_threshold: 0.5,
  stress: 0.71,
  stress_threshold: 0.5,
};

const settings = {
  asr_engine: 'faster_whisper',
  available_engines: ['faster_whisper'],
  demo_mode: true,
  profile: 'real',
  models: {
    asr: 'faster-whisper-large-v3',
    speaker: 'ecapa-tdnn-voxceleb',
    antispoof: 'aasist-asvspoof2019-la',
    prosody: 'fake-energy-zcr',
  },
  thresholds: { t_low: 0.3, t_high: 0.6, t_final: 0.65, t_voice: 0.5 },
};

let demoMode: boolean;
let sent: string[];
let client: ApiClient;
const onClose = vi.fn();

function item(
  step: StepClip['step'],
  number: number,
  analysis: Partial<ClipAnalysis> | null,
): StepClip {
  return {
    step,
    number,
    clip: new Blob([step]),
    analysis: analysis && { ...nothing, ...analysis },
  };
}

function view(clips: readonly StepClip[], covered = false) {
  return (
    <I18nProvider>
      <AnalysisPanel
        client={client}
        clips={clips}
        covered={covered}
        title={createRef()}
        onClose={onClose}
      />
    </I18nProvider>
  );
}

/** Shows the panel and waits for the options of the backend. */
async function show(clips: readonly StepClip[]) {
  const shown = render(view(clips));
  await screen.findByRole('heading', { name: enMessages['demo.live.models'] });
  return shown;
}

function entry(label: string) {
  return within(screen.getByRole('article', { name: label }));
}

beforeEach(() => {
  demoMode = true;
  sent = [];
  onClose.mockReset();
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe(): void {}
      disconnect(): void {}
    },
  );
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>((input) => {
      const { method, url } = input as Request;
      sent.push(`${method} ${new URL(url).pathname.replace('/api', '')}`);
      if (method === 'PUT') {
        demoMode = true;
        return Promise.resolve(Response.json({ enabled: true }));
      }
      return Promise.resolve(Response.json({ ...settings, demo_mode: demoMode }));
    }),
  );
  client = newClient();
});

/** The client keeps the `fetch` it finds when it is created. */
function newClient(): ApiClient {
  return createApiClient('http://127.0.0.1:8000/api');
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe('AnalysisPanel', () => {
  it('lists the clips from the latest, each with its spectrogram', async () => {
    await show([
      item('name', 1, name),
      item('question', 1, { heard: 'Maths.', answer_ok: true, voice: 0.8, spoof: 0.1 }),
      item('digits', 1, { heard: '5 8 3', digits_ok: false, spoof: 0.1 }),
    ]);

    const written = screen
      .getAllByRole('heading', { level: 3 })
      .map((heading) => heading.textContent);
    expect(written).toEqual([
      'Digits',
      'Question 1',
      'Name and surname',
      enMessages['demo.live.models'],
    ]);
    expect(entry('Name and surname').getByText('Ada Lovelace.')).toBeDefined();
    expect(entry('Question 1').getByText(enMessages['demo.live.match'])).toBeDefined();
    expect(entry('Digits').getByText(enMessages['demo.live.noMatch'])).toBeDefined();
    expect(document.querySelectorAll('.clip')).toHaveLength(3);
  });

  it('writes each score with its thresholds and what they mean', async () => {
    await show([item('name', 1, name)]);
    const { getByText, queryByText } = entry('Name and surname');

    expect(getByText('0.42')).toBeDefined();
    expect(getByText(/Between T_low \(0\.30\) and T_high \(0\.60\)/)).toBeDefined();
    // Below T_voice, and above the stress threshold: neither is a failure of one clip.
    expect(getByText(/T_voice \(0\.50\) is checked only at the end/)).toBeDefined();
    expect(getByText(/The threshold \(0\.50\) is checked only at the end/)).toBeDefined();
    expect(getByText(/Not above the threshold \(0\.50\)/)).toBeDefined();
    expect(document.querySelector('[data-bad]')).toBeNull();
    // The answer and the digits were not checked here.
    expect(queryByText(enMessages['demo.live.answer'])).toBeNull();
    expect(queryByText(enMessages['demo.digits'])).toBeNull();
  });

  it('tells how the voice on the name sets the number of questions', async () => {
    const { rerender } = await show([item('name', 1, { ...name, voice: 0.6 })]);
    expect(screen.getByText(/the fewest questions/)).toBeDefined();
    rerender(view([item('name', 1, { ...name, voice: 0.29 })]));
    expect(screen.getByText(/the most questions/)).toBeDefined();
  });

  it('marks a spoof score above its threshold, because one clip is enough', async () => {
    await show([item('name', 1, { ...name, spoof: 0.9 })]);
    expect(screen.getByText(/one clip is enough to be rejected/)).toBeDefined();
    expect(document.querySelectorAll('[data-bad]')).toHaveLength(1);
  });

  it('says that a missing score was not computed, never that the answer was wrong', async () => {
    await show([
      item('question', 1, {
        heard: 'History.',
        answer_ok: false,
        t_voice: 0.5,
        spoof: 0,
        spoof_threshold: 0.5,
        stress: 0.2,
        stress_threshold: 0.5,
      }),
    ]);
    const { getByText } = entry('Question 1');
    expect(getByText(enMessages['demo.live.notComputed'])).toBeDefined();
    expect(getByText(enMessages['demo.live.noMatch'])).toBeDefined();
    // Only the spoof score is really zero.
    expect(screen.getAllByText('0.00')).toHaveLength(1);
    expect(document.body.textContent).not.toMatch(/wrong|decoy/i);
  });

  it('explains the clips of an enrollment, which have no scores', async () => {
    await show([item('take', 2, {}), item('question', 1, { heard: 'Maths.' })]);

    const take = entry('Name, recording 2');
    expect(take.getByText(enMessages['demo.live.takeOnly'])).toBeDefined();
    expect(take.queryByText(enMessages['demo.live.heard'])).toBeNull();
    const answer = entry('Question 1');
    expect(answer.getByText('Maths.')).toBeDefined();
    expect(answer.getByText(enMessages['demo.live.textOnly'])).toBeDefined();
    expect(document.querySelectorAll('.clip')).toHaveLength(2);
  });

  it('lists the models with a readable name and their purpose', async () => {
    await show([]);
    expect(screen.getByText('Whisper large-v3 (faster-whisper)')).toBeDefined();
    expect(screen.getByText('ECAPA-TDNN (VoxCeleb)')).toBeDefined();
    expect(screen.getByText('AASIST (ASVspoof 2019 LA)')).toBeDefined();
    expect(screen.getByText('Test stand-in (fake-energy-zcr)')).toBeDefined();
    expect(screen.getByText(enMessages['demo.model.antispoofHelp'])).toBeDefined();
    expect(screen.getByText(enMessages['demo.live.empty'])).toBeDefined();
  });

  it('says that the demo mode is off and turns it on', async () => {
    demoMode = false;
    await show([item('name', 1, null)]);
    expect(screen.getByText(enMessages['demo.live.off'])).toBeDefined();
    expect(screen.queryByRole('article')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: enMessages['demo.live.turnOn'] }));
    expect(await screen.findByText(enMessages['demo.live.empty'])).toBeDefined();
    expect(screen.queryByText(enMessages['demo.live.off'])).toBeNull();
    // The clip taken before has no analysis, so there is nothing to show of it.
    expect(screen.queryByRole('article')).toBeNull();
    await waitFor(() =>
      expect(sent).toEqual(['GET /admin/settings', 'PUT /admin/demo-mode', 'GET /admin/settings']),
    );
  });

  it('follows the demo mode turned off from another page', async () => {
    const first = item('name', 1, name);
    const { rerender } = await show([first]);
    expect(screen.getAllByRole('article')).toHaveLength(1);

    demoMode = false;
    rerender(view([first, item('question', 1, null)]));
    expect(await screen.findByText(enMessages['demo.live.off'])).toBeDefined();
    expect(screen.queryByRole('article')).toBeNull();
  });

  it('reads the options again after the preferences, which can change them', async () => {
    const { rerender } = await show([]);
    rerender(view([], true));
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(onClose).not.toHaveBeenCalled();
    expect(sent).toHaveLength(1);

    rerender(view([]));
    await waitFor(() => expect(sent).toHaveLength(2));
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('keeps the clips in sight when the backend cannot be reached', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(() => Promise.reject(new TypeError('Failed to fetch'))),
    );
    client = newClient();
    render(view([item('name', 1, name)]));
    expect((await screen.findByRole('alert')).textContent).toBe(enMessages['admin.error.generic']);
    expect(screen.getByText('Ada Lovelace.')).toBeDefined();
  });

  it('writes everything in the language of the interface', async () => {
    localStorage.setItem(languageStorageKey, 'it');
    render(view([item('name', 1, name)]));
    expect(await screen.findByText(itMessages['demo.live.models'])).toBeDefined();
    expect(screen.getByText('0,42')).toBeDefined();
    expect(screen.getByText(/Tra T_low \(0,30\) e T_high \(0,60\)/)).toBeDefined();
  });
});
