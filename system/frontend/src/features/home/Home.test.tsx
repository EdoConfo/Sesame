import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from '../../api/client.ts';
import { fakeBrowser, restoreBrowser } from '../../components/Door/fakeBrowser.ts';
import { timing } from '../../components/Door/timing.ts';
import { fakeMicrophone, type FakeMicrophone } from '../../components/Recorder/fakeMicrophone.ts';
import { dropMicrophone } from '../../components/Recorder/microphone.ts';
import { enMessages, type MessageKey } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { itMessages } from '../../i18n/it.ts';
import { languageStorageKey } from '../../i18n/storage.ts';
import { preferenceKeys } from '../preferences/preferences.ts';
import { Home, type HomeProps } from './index.ts';
import { backendUrl, pass, stubFetch, type Reply, type SentRequest } from './testTools.ts';

const sessionId = 'session-1';
const prefix = `/sessions/${sessionId}`;

const questions = [
  'What was your favourite subject in primary school?',
  'Which room of your childhood home did you like most?',
];

const digits = '583920';

/**
 * Replaces `fetch` with a fake backend answering the verification endpoints.
 *
 * @param outcome - Decision returned for the digits.
 * @param overrides - Replies for `METHOD /path` keys, each used once before the default reply.
 * @param delayMs - Time the backend takes to answer, in milliseconds.
 * @returns Every request received, in order.
 */
function stubBackend(
  outcome = 'accept',
  overrides: Readonly<Record<string, Reply[]>> = {},
  delayMs = 0,
): SentRequest[] {
  let answered = 0;
  const defaultReply = (key: string): Reply => {
    switch (key) {
      case 'POST /sessions':
        answered = 0;
        return [201, { session_id: sessionId, expires_in_s: 300, max_clip_s: 12 }];
      case `POST ${prefix}/name`:
        return [200, { session_id: sessionId, step: 'name' }];
      case `GET ${prefix}/question`: {
        const question = questions[answered] ?? null;
        return [200, { question, done: question === null, answer_timeout_s: 20 }];
      }
      case `POST ${prefix}/answer`:
        answered += 1;
        return [200, { session_id: sessionId, step: 'answer' }];
      case `GET ${prefix}/challenge`:
        return [200, { digits, timeout_s: 10 }];
      case `POST ${prefix}/digits`:
        return [200, { outcome }];
      default:
        return [404, {}];
    }
  };
  return stubFetch(defaultReply, overrides, delayMs);
}

/** Time the leaves take to shut after an access, with some room, in milliseconds. */
const shutMs = 5000;

const demoDetails = {
  answers_asked: 2,
  answers_ok: 2,
  digits_ok: true,
  duress: false,
  fused: 0.88,
  spoof: 0.04,
  spoof_threshold: 0.5,
  stress: 0.21,
  stress_threshold: 0.5,
  t_final: 0.5,
  t_voice: 0.5,
  voice: 0.82,
};

/** What the backend adds to a reply in demo mode. */
const analysis = {
  heard: 'A text heard only by the system',
  voice: 0.42,
  t_low: 0.3,
  t_high: 0.6,
  t_voice: 0.5,
  spoof: 0.04,
  spoof_threshold: 0.5,
  stress: 0.21,
  stress_threshold: 0.5,
  answer_ok: null,
  digits_ok: null,
};

const adminSettings = {
  asr_engine: 'faster_whisper',
  available_engines: ['faster_whisper'],
  demo_mode: true,
  profile: 'fake',
  models: { asr: 'a', speaker: 'b', antispoof: 'c', prosody: 'd' },
  thresholds: { t_final: 0.5, t_high: 0.6, t_low: 0.3, t_voice: 0.5 },
};

/** Replies of a backend in demo mode, enough for two accesses. */
function demoReplies(): Record<string, Reply[]> {
  const twice = (body: unknown): Reply[] => Array.from({ length: 2 }, () => [200, body]);
  return {
    'GET /admin/settings': Array.from({ length: 20 }, () => [200, adminSettings]),
    [`POST ${prefix}/name`]: twice({ session_id: sessionId, step: 'name', analysis }),
    [`POST ${prefix}/digits`]: twice({ outcome: 'accept', demo: demoDetails, analysis }),
  };
}

let microphone: FakeMicrophone;

/** Shows the home with the door already shut. */
async function renderHome(props: Partial<HomeProps> = {}) {
  const home = (changed: Partial<HomeProps> = {}) => (
    <I18nProvider>
      <Home
        client={createApiClient(backendUrl)}
        admin={false}
        covered={false}
        onPreferences={() => undefined}
        {...props}
        {...changed}
      />
    </I18nProvider>
  );
  const { rerender } = render(home());
  await pass(100);
  return (changed: Partial<HomeProps>) => rerender(home(changed));
}

function door(): HTMLElement {
  return screen.getByRole('button', { name: enMessages['door.label'] });
}

/** Holds the door for a while and releases it. */
async function hold(milliseconds = 1000) {
  fireEvent.pointerDown(door(), { button: 0 });
  await pass(milliseconds);
  fireEvent.pointerUp(door());
  await pass(0);
}

/** Says something and waits for the next step. */
async function speak() {
  await hold();
  await pass(timing.receivedMs + 100);
}

/** Goes from the start to the digits. */
async function reachDigits() {
  await speak();
  await speak();
  await speak();
  expect(screen.getByRole('heading', { name: digits })).toBeDefined();
}

function click(key: MessageKey) {
  fireEvent.click(screen.getByRole('button', { name: enMessages[key] }));
}

function shows(text: string): boolean {
  return screen.queryByText(text) !== null;
}

function alertText(): string | null {
  return screen.getByRole('alert').textContent;
}

/** The whole page, without the numbers that tell one door from the other. */
function page(): string {
  return document.body.innerHTML.replace(/door\d+/g, 'door');
}

function timeLeft(): string | null {
  return screen.getByRole('timer').textContent;
}

beforeEach(() => {
  fakeBrowser();
  microphone = fakeMicrophone();
  // The opening has its own test: everywhere else the door is ready at once.
  localStorage.setItem(preferenceKeys.opening, 'off');
});

afterEach(() => {
  cleanup();
  dropMicrophone();
  restoreBrowser();
  localStorage.clear();
});

describe('Home', () => {
  it('asks the person to be alone before anything is sent', async () => {
    const sent = stubBackend();
    await renderHome();

    expect(shows(enMessages['home.alone'])).toBe(true);
    expect(shows(enMessages['door.holdName'])).toBe(true);
    expect(screen.getByRole('button', { name: enMessages['preferences.title'] })).toBeDefined();
    expect(sent).toEqual([]);
  });

  it('does not mention the space bar on a touch screen', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('coarse') }));
    stubBackend();
    await renderHome();
    expect(shows(enMessages['door.holdNameTouch'])).toBe(true);

    await speak();
    expect(shows(enMessages['door.holdTouch'])).toBe(true);
  });

  it('plays the opening animation unless it was turned off', async () => {
    stubBackend();
    localStorage.removeItem(preferenceKeys.opening);
    await renderHome();
    expect(door().dataset.mode).toBe('intro');
    expect(shows(enMessages['home.alone'])).toBe(false);

    await pass(10000);
    expect(door().dataset.mode).toBe('idle');
    expect(shows(enMessages['home.alone'])).toBe(true);
  });

  it('goes through every step and sends each clip to its endpoint', async () => {
    const sent = stubBackend();
    await renderHome();

    await speak();
    expect(screen.getByRole('heading', { name: questions[0] ?? '' })).toBeDefined();
    expect(timeLeft()).toBe('20 seconds left');
    // The questions asked tell nothing, but their number would suggest how the voice did.
    expect(document.body.textContent).not.toMatch(/\d of \d/);
    expect(screen.queryByRole('button', { name: enMessages['preferences.title'] })).toBeNull();

    await speak();
    expect(screen.getByRole('heading', { name: questions[1] ?? '' })).toBeDefined();

    await speak();
    expect(screen.getByRole('heading', { name: digits })).toBeDefined();
    expect(shows(enMessages['verification.digits.instructions'])).toBe(true);
    expect(timeLeft()).toBe('10 seconds left');

    await speak();
    expect(shows(enMessages['verification.result.accepted'])).toBe(true);
    expect(door().dataset.mode).toBe('granted');

    const clip = ['audio'];
    expect(sent).toEqual([
      { method: 'POST', path: '/sessions', body: { language: 'en' } },
      { method: 'POST', path: `${prefix}/name`, body: clip },
      { method: 'GET', path: `${prefix}/question`, body: null },
      { method: 'POST', path: `${prefix}/answer`, body: clip },
      { method: 'GET', path: `${prefix}/question`, body: null },
      { method: 'POST', path: `${prefix}/answer`, body: clip },
      { method: 'GET', path: `${prefix}/question`, body: null },
      { method: 'GET', path: `${prefix}/challenge`, body: null },
      { method: 'POST', path: `${prefix}/digits`, body: clip },
    ]);
  });

  it('asks the questions in the language of the interface', async () => {
    localStorage.setItem(languageStorageKey, 'it');
    const sent = stubBackend();
    await renderHome();
    expect(shows(itMessages['door.holdName'])).toBe(true);

    const italianDoor = screen.getByRole('button', { name: itMessages['door.label'] });
    fireEvent.pointerDown(italianDoor, { button: 0 });
    await pass(1000);
    fireEvent.pointerUp(italianDoor);
    await pass(100);

    expect(sent[0]?.body).toEqual({ language: 'it' });
  });

  it('stops a clip at the longest length accepted by the server', async () => {
    const sent = stubBackend();
    await renderHome();
    await speak();

    // The session accepts 12 seconds: the clip is sent while the door is still held.
    fireEvent.pointerDown(door(), { button: 0 });
    await pass(11000);
    expect(door().dataset.mode).toBe('recording');
    await pass(1500);
    expect(sent.filter(({ path }) => path.endsWith('/answer'))).toHaveLength(1);
  });

  it('confirms a clip for the same time whatever the server takes to answer', async () => {
    for (const delayMs of [0, 3000]) {
      stubBackend('accept', {}, delayMs);
      await renderHome();
      await hold();
      expect(shows(enMessages['door.received'])).toBe(true);
      await pass(timing.receivedMs - 1);
      expect(door().dataset.mode).toBe('received');
      await pass(1);
      expect(shows(enMessages['door.received'])).toBe(false);
      cleanup();
    }
  });

  it('shows an alarm exactly as an acceptance, at every moment', async () => {
    const watch = async (outcome: string) => {
      stubBackend(outcome, {
        [`POST ${prefix}/digits`]: [[200, { outcome, demo: demoDetails }]],
      });
      await renderHome();
      await reachDigits();
      await hold();
      const seen: string[] = [];
      for (let moment = 0; moment < 40; moment += 1) {
        await pass(100);
        seen.push(page());
      }
      expect(shows(enMessages['verification.result.accepted'])).toBe(true);
      click('verification.restart');
      await pass(300);
      seen.push(page());
      cleanup();
      dropMicrophone();
      return seen;
    };

    // The same instant, because the animations follow the clock.
    const start = Date.now();
    const alarm = await watch('alarm');
    vi.setSystemTime(start);
    const accept = await watch('accept');

    expect(alarm).toEqual(accept);
    expect(alarm.join()).not.toContain('alarm');
  });

  it('shows the rejection and lets the person start again', async () => {
    const sent = stubBackend('reject');
    await renderHome();
    await reachDigits();
    await speak();
    expect(shows(enMessages['verification.result.rejected'])).toBe(true);
    expect(door().dataset.mode).toBe('denied');

    click('verification.restart');
    await pass(100);
    expect(shows(enMessages['home.alone'])).toBe(true);

    await speak();
    expect(sent.filter(({ path }) => path === '/sessions')).toHaveLength(2);
  });

  it('shuts the door after an access, before it can be used again', async () => {
    const sent = stubBackend();
    await renderHome();
    await reachDigits();
    await speak();
    await pass(shutMs);

    click('verification.restart');
    await pass(100);
    expect(shows(enMessages['home.alone'])).toBe(false);
    const before = sent.length;
    await hold(500);
    expect(sent).toHaveLength(before);

    await pass(shutMs);
    expect(shows(enMessages['home.alone'])).toBe(true);
    await speak();
    expect(screen.getByRole('heading', { name: questions[0] ?? '' })).toBeDefined();
  });

  it.each([
    'invalid_language',
    'clip_invalid',
    'clip_silent',
    'clip_too_short',
    'name_not_recognized',
    'name_locked',
    'storage_unavailable',
    'internal_error',
  ] as const)('stays on the same step after the error %s', async (code) => {
    const sent = stubBackend('accept', {
      [`POST ${prefix}/name`]: [[422, { code, message: 'Refused.' }]],
    });
    await renderHome();

    await speak();
    expect(alertText()).toBe(enMessages[`verification.error.${code}`]);
    expect(screen.queryByRole('timer')).toBeNull();

    await speak();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByRole('heading', { name: questions[0] ?? '' })).toBeDefined();
    // The session goes on: a new one would be a second attempt.
    expect(sent.filter(({ path }) => path === '/sessions')).toHaveLength(1);
  });

  it('keeps the digits on screen when they were not recognized', async () => {
    stubBackend('accept', {
      [`POST ${prefix}/digits`]: [[422, { code: 'digits_not_recognized', message: 'None.' }]],
    });
    await renderHome();
    await reachDigits();

    await speak();
    expect(alertText()).toBe(enMessages['verification.error.digits_not_recognized']);
    expect(screen.getByRole('heading', { name: digits })).toBeDefined();
  });

  it.each(['session_expired', 'session_not_found', 'step_out_of_order'] as const)(
    'goes back to the start after the error %s',
    async (code) => {
      const sent = stubBackend('accept', {
        [`POST ${prefix}/answer`]: [[410, { code, message: 'Over.' }]],
      });
      await renderHome();
      await speak();

      await speak();
      expect(alertText()).toBe(enMessages[`verification.error.${code}`]);
      expect(shows(enMessages['home.alone'])).toBe(true);
      expect(shows(questions[0] ?? '')).toBe(false);

      await speak();
      expect(sent.filter(({ path }) => path === '/sessions')).toHaveLength(2);
    },
  );

  it('asks to repeat a clip without a voice, while the time goes on', async () => {
    const sent = stubBackend();
    await renderHome();
    await speak();
    const before = sent.length;

    microphone.sample = 0;
    await hold(3000);
    expect(alertText()).toBe(enMessages['door.unheard']);
    expect(sent).toHaveLength(before);
    expect(screen.getByRole('heading', { name: questions[0] ?? '' })).toBeDefined();
    expect(timeLeft()).toBe('17 seconds left');

    microphone.sample = 0.1;
    await speak();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByRole('heading', { name: questions[1] ?? '' })).toBeDefined();
  });

  it('does not give more time after an answer refused by the server', async () => {
    stubBackend('accept', {
      [`POST ${prefix}/answer`]: [[422, { code: 'answer_not_recognized', message: 'No answer.' }]],
    });
    await renderHome();
    await speak();
    await pass(5000);

    await speak();
    expect(alertText()).toBe(enMessages['verification.error.answer_not_recognized']);
    expect(timeLeft()).toBe('13 seconds left');
  });

  it('warns who speaks too softly while the door is held', async () => {
    stubBackend();
    await renderHome();
    microphone.sample = 0;

    fireEvent.pointerDown(door(), { button: 0 });
    await pass(1000);
    expect(shows(enMessages['door.listening'])).toBe(true);
    await pass(1500);
    expect(shows(enMessages['door.silence'])).toBe(true);
    microphone.sample = 0.1;
    await pass(200);
    expect(shows(enMessages['door.listening'])).toBe(true);
  });

  it('asks to keep holding after a press that is too short', async () => {
    const sent = stubBackend();
    await renderHome();
    await hold(100);

    expect(shows(enMessages['door.holdLonger'])).toBe(true);
    expect(sent).toEqual([]);
  });

  it('explains how to allow the microphone when it is denied', async () => {
    stubBackend();
    microphone.queryPermission.mockResolvedValue({ state: 'denied' });
    microphone.getUserMedia.mockRejectedValue(new DOMException('No', 'NotAllowedError'));
    await renderHome();
    await hold();

    expect(alertText()).toBe(enMessages['recorder.permissionDenied']);
  });

  it('gives up a verification with Cancel', async () => {
    const sent = stubBackend();
    await renderHome();
    await speak();

    click('home.cancel');
    expect(shows(questions[0] ?? '')).toBe(false);
    expect(shows(enMessages['home.alone'])).toBe(true);
    await speak();
    expect(sent.filter(({ path }) => path === '/sessions')).toHaveLength(2);
  });

  it('loads the question again when it could not be loaded', async () => {
    const down: Reply = [503, { code: 'storage_unavailable', message: 'Down.' }];
    const sent = stubBackend('accept', { [`GET ${prefix}/question`]: [down, down] });
    await renderHome();

    await speak();
    expect(alertText()).toBe(enMessages['verification.error.storage_unavailable']);
    // The name was taken: saying it again would break the session.
    const before = sent.length;
    await hold();
    expect(sent).toHaveLength(before);

    click('verification.retry');
    await pass(100);
    expect(alertText()).toBe(enMessages['verification.error.storage_unavailable']);
    click('verification.retry');
    await pass(100);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByRole('heading', { name: questions[0] ?? '' })).toBeDefined();
  });

  it('loads the digits again when they could not be loaded', async () => {
    stubBackend('accept', {
      [`GET ${prefix}/challenge`]: [[503, { code: 'internal_error', message: 'Oops.' }]],
    });
    await renderHome();
    await speak();
    await speak();
    await speak();
    expect(alertText()).toBe(enMessages['verification.error.internal_error']);
    expect(shows(questions[1] ?? '')).toBe(false);

    click('verification.retry');
    await pass(100);
    expect(screen.getByRole('heading', { name: digits })).toBeDefined();
  });

  it('never shows the scores to a user', async () => {
    stubBackend('accept', {
      [`POST ${prefix}/digits`]: [[200, { outcome: 'accept', demo: demoDetails }]],
    });
    await renderHome();
    await reachDigits();
    await speak();

    expect(shows(enMessages['verification.result.accepted'])).toBe(true);
    expect(shows(enMessages['demo.title'])).toBe(false);
    expect(shows(enMessages['demo.clips.title'])).toBe(false);
    expect(shows(enMessages['demo.label.question'])).toBe(false);
  });

  it('shows no scores to an admin when the demo mode is off', async () => {
    stubBackend();
    await renderHome({ admin: true });
    await reachDigits();
    await speak();

    expect(shows(enMessages['verification.result.accepted'])).toBe(true);
    expect(shows(enMessages['demo.title'])).toBe(false);
    expect(shows(enMessages['demo.clips.title'])).toBe(false);
    expect(shows(enMessages['demo.label.question'])).toBe(false);
  });

  it('shows the scores to an admin and sends who was really speaking', async () => {
    const thresholds = { t_final: 0.5, t_high: 0.7, t_low: 0.35, t_voice: 0.5 };
    const sent = stubBackend('accept', {
      [`POST ${prefix}/digits`]: [[200, { outcome: 'accept', demo: demoDetails }]],
      'GET /admin/settings': [[200, { demo_mode: true, thresholds }]],
      [`POST ${prefix}/label`]: [[200, { session_id: sessionId, true_label: 'replay' }]],
    });
    await renderHome({ admin: true });
    await reachDigits();
    await speak();

    expect(shows(enMessages['verification.result.accepted'])).toBe(true);
    expect(screen.getByRole('heading', { name: enMessages['demo.title'] })).toBeDefined();
    expect(shows('Questions answered correctly: 2 of 2')).toBe(true);
    expect(shows(enMessages['demo.tLow'])).toBe(true);

    fireEvent.click(screen.getByLabelText(enMessages['demo.label.replay']));
    click('demo.label.send');
    await pass(100);

    expect(shows(enMessages['demo.label.saved'])).toBe(true);
    expect(sent.at(-1)).toEqual({
      method: 'POST',
      path: `${prefix}/label`,
      body: { true_label: 'replay' },
    });
  });

  it('shows to an admin the clips taken in this access, and only those', async () => {
    const demoReply = (): Reply => [200, { outcome: 'reject', demo: demoDetails }];
    stubBackend('reject', {
      [`POST ${prefix}/name`]: [[422, { code: 'name_not_recognized', message: 'No name.' }]],
      [`POST ${prefix}/digits`]: [demoReply(), demoReply()],
    });
    await renderHome({ admin: true });
    const names = () =>
      [...document.querySelectorAll('.clip figcaption')].map((caption) => caption.textContent);
    const expected = ['Name and surname', 'Question 1', 'Question 2', 'Digits'];

    // The server refuses the first clip, so it is not part of the analysis.
    await speak();
    await reachDigits();
    expect(names()).toEqual([]);
    await speak();
    expect(names()).toEqual(expected);

    click('verification.restart');
    await pass(100);
    expect(names()).toEqual([]);
    await reachDigits();
    await speak();
    expect(names()).toEqual(expected);
  });

  it('gives nothing of the analysis to a user, whatever the server tells', async () => {
    const watch = async (overrides: Record<string, Reply[]>) => {
      const sent = stubBackend('accept', overrides);
      await renderHome();
      const seen = [page()];
      for (let clip = 0; clip < 4; clip += 1) {
        await hold();
        seen.push(page());
        await pass(timing.receivedMs + 100);
        seen.push(page());
      }
      cleanup();
      dropMicrophone();
      return { seen, sent };
    };

    const start = Date.now();
    const plain = await watch({});
    vi.setSystemTime(start);
    const demo = await watch(demoReplies());

    // With the demo mode on, the page of a user is the same at every step.
    expect(demo).toEqual(plain);
    const pages = demo.seen.join();
    expect(pages).toContain(enMessages['verification.result.accepted']);
    expect(pages).not.toContain(analysis.heard);
    expect(pages).not.toContain(enMessages['demo.live.title']);
    expect(pages).not.toContain('analysis');
    expect(demo.sent.map(({ path }) => path)).not.toContain('/admin/settings');
  });

  it('shows each clip in the analysis as it is taken, until a new access starts', async () => {
    stubBackend('accept', demoReplies());
    await renderHome({ admin: true });
    click('demo.live.title');
    await pass(100);
    const labels = () =>
      [...document.querySelectorAll('article')].map((entry) => entry.getAttribute('aria-label'));
    expect(shows(enMessages['demo.live.empty'])).toBe(true);

    await speak();
    expect(labels()).toEqual(['Name and surname']);
    expect(shows(analysis.heard)).toBe(true);

    await speak();
    await speak();
    await speak();
    // The answers of this backend come without an analysis.
    expect(labels()).toEqual(['Digits', 'Name and surname']);
    // The decision is under the outcome, the clips only in the panel while it is open.
    expect(shows(enMessages['demo.title'])).toBe(true);
    expect(shows(enMessages['demo.clips.title'])).toBe(false);
    click('demo.live.close');
    expect(shows(enMessages['demo.clips.title'])).toBe(true);

    click('demo.live.title');
    click('verification.restart');
    await pass(shutMs);
    expect(labels()).toEqual([]);
    expect(shows(analysis.heard)).toBe(false);
    expect(shows(enMessages['demo.live.empty'])).toBe(true);
  });

  it('opens and closes the analysis without touching the recording or the countdown', async () => {
    const sent = stubBackend('accept', demoReplies());
    await renderHome({ admin: true });
    await speak();
    await pass(3000);
    const before = Number.parseInt(timeLeft() ?? '', 10);
    click('demo.live.title');
    await pass(1000);
    expect(Number.parseInt(timeLeft() ?? '', 10)).toBe(before - 1);

    fireEvent.keyDown(document.body, { code: 'Space' });
    await pass(500);
    expect(door().dataset.mode).toBe('recording');
    const recorders = microphone.recorders.length;
    click('demo.live.close');
    await pass(200);
    click('demo.live.title');
    await pass(200);
    expect(door().dataset.mode).toBe('recording');
    fireEvent.keyDown(document.body, { key: 'Escape' });
    await pass(200);
    expect(document.querySelector('.analysis')).toBeNull();
    expect(door().dataset.mode).toBe('recording');
    expect(microphone.recorders).toHaveLength(recorders);

    fireEvent.keyUp(document.body, { code: 'Space' });
    await pass(100);
    expect(sent.filter(({ path }) => path.endsWith('/answer'))).toHaveLength(1);
  });

  it('moves the focus into the analysis and back only for the keyboard', async () => {
    stubBackend('accept', demoReplies());
    await renderHome({ admin: true });
    const button = screen.getByRole('button', { name: enMessages['demo.live.title'] });
    expect(button.getAttribute('aria-expanded')).toBe('false');

    button.focus();
    fireEvent.click(button);
    expect(button.getAttribute('aria-expanded')).toBe('true');
    const title = screen.getByRole('heading', { name: enMessages['demo.live.title'] });
    expect(document.activeElement).toBe(title);
    // The title is not a control: the space bar still moves the door.
    fireEvent.keyDown(title, { code: 'Space' });
    await pass(500);
    expect(door().dataset.mode).toBe('recording');
    fireEvent.keyUp(title, { code: 'Space' });
    fireEvent.keyDown(title, { key: 'Escape' });
    expect(document.activeElement).toBe(button);

    fireEvent.click(button, { detail: 1 });
    const close = screen.getByRole('button', { name: enMessages['demo.live.close'] });
    close.focus();
    fireEvent.click(close, { detail: 1 });
    expect(document.activeElement).toBe(document.body);
  });

  it('covers the home with the analysis on a phone, but never while it listens', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('max-width') }));
    stubBackend('accept', demoReplies());
    await renderHome({ admin: true });
    const covered = () => document.querySelector('.home')?.hasAttribute('inert');

    fireEvent.pointerDown(door(), { button: 0 });
    await pass(500);
    click('demo.live.title');
    await pass(100);
    expect(covered()).toBe(false);
    fireEvent.pointerUp(door());
    await pass(100);
    expect(covered()).toBe(true);
    click('demo.live.close');
    expect(covered()).toBe(false);
  });

  it('closes and empties the analysis in the interface of the user', async () => {
    stubBackend('accept', demoReplies());
    const update = await renderHome({ admin: true });
    click('demo.live.title');
    await pass(100);
    update({ admin: false });
    expect(document.querySelector('.analysis-slot')).toBeNull();
    expect(screen.queryByRole('button', { name: enMessages['demo.live.title'] })).toBeNull();
    update({ admin: true });
    expect(document.querySelector('.analysis')).toBeNull();
  });

  it('listens to the space bar, unless the preferences cover the home', async () => {
    const sent = stubBackend();
    const update = await renderHome();
    const holdSpace = async () => {
      fireEvent.keyDown(document.body, { code: 'Space' });
      await pass(1000);
      fireEvent.keyUp(document.body, { code: 'Space' });
      await pass(100);
    };

    update({ covered: true });
    await holdSpace();
    expect(sent).toEqual([]);
    expect(microphone.openCount()).toBe(0);

    update({ covered: false });
    await holdSpace();
    expect(sent[0]?.path).toBe('/sessions');
  });

  it('shows the connection error when the backend cannot be reached', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(() => Promise.reject(new TypeError('Failed to fetch'))),
    );
    await renderHome();
    await speak();

    expect(alertText()).toBe(enMessages['verification.error.generic']);
    expect(shows(enMessages['home.alone'])).toBe(true);
  });

  it('shows the server error when the backend fails without an error code', async () => {
    // An unhandled exception in the backend answers with plain text and no `code`.
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(() =>
        Promise.resolve(new Response('Internal Server Error', { status: 500 })),
      ),
    );
    await renderHome();
    await speak();

    expect(alertText()).toBe(enMessages['verification.error.internal_error']);
    expect(shows(enMessages['home.alone'])).toBe(true);
  });
});
