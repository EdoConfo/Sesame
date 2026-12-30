import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from '../../api/client.ts';
import { fakeBrowser, restoreBrowser } from '../../components/Door/fakeBrowser.ts';
import { fakeMicrophone, type FakeMicrophone } from '../../components/Recorder/fakeMicrophone.ts';
import { dropMicrophone } from '../../components/Recorder/microphone.ts';
import { enMessages, type MessageKey } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { languageStorageKey } from '../../i18n/storage.ts';
import { preferenceKeys } from '../preferences/preferences.ts';
import { Home } from './index.ts';
import { backendUrl, pass, stubFetch, type Reply, type SentRequest } from './testTools.ts';

const enrollmentId = 'enr-1';
const prefix = `/enrollments/${enrollmentId}`;

const questions = [
  { id: 'q07', text: 'What was your favourite subject in primary school?' },
  { id: 'q21', text: 'Which room of your childhood home did you like most?' },
];
const [firstQuestion, lastQuestion] = questions.map(({ text }) => text) as [string, string];

/**
 * Replaces `fetch` with a fake backend answering the enrollment endpoints.
 *
 * As the real one, it forgets the enrollment once it is finished, and then the name is taken.
 *
 * @param overrides - Replies for `METHOD /path` keys, each used once before the default reply.
 * @param assigned - Questions assigned to the enrollment.
 * @returns Every request received, in order.
 */
function stubBackend(
  overrides: Readonly<Record<string, Reply[]>> = {},
  assigned: typeof questions = questions,
): SentRequest[] {
  let nameTakes = 0;
  let finished = false;
  const answered = new Set<string | undefined>();
  return stubFetch((key) => {
    if (finished) {
      return key === 'POST /enrollments'
        ? [409, { code: 'profile_exists', message: 'Taken.' }]
        : [404, { code: 'enrollment_not_found', message: 'Gone.' }];
    }
    if (key === 'POST /enrollments') {
      nameTakes = 0;
      answered.clear();
      const body = {
        enrollment_id: enrollmentId,
        question_ids: assigned.map(({ id }) => id),
        questions: assigned,
        min_name_takes: 2,
        max_name_takes: 3,
        max_clip_s: 12,
      };
      return [201, body];
    }
    if (key === `POST ${prefix}/voice`) {
      if (nameTakes === 3) {
        return [409, { code: 'too_many_takes', message: 'Too many.' }];
      }
      nameTakes += 1;
      return [200, { name_takes: nameTakes }];
    }
    const answer = new RegExp(`^POST ${prefix}/answers/(\\w+)$`).exec(key);
    if (answer !== null) {
      if (answered.has(answer[1])) {
        return [409, { code: 'answer_exists', message: 'Answered.' }];
      }
      answered.add(answer[1]);
      return [200, { question_id: answer[1] }];
    }
    const redone = new RegExp(`^PUT ${prefix}/voice/(\\d+)$`).exec(key);
    if (redone !== null) {
      return Number(redone[1]) <= nameTakes
        ? [200, { name_takes: nameTakes }]
        : [404, { code: 'take_not_found', message: 'No take.' }];
    }
    const replaced = new RegExp(`^PUT ${prefix}/answers/(\\w+)$`).exec(key);
    if (replaced !== null) {
      return answered.has(replaced[1])
        ? [200, { question_id: replaced[1] }]
        : [404, { code: 'answer_not_found', message: 'No answer.' }];
    }
    if (key === `POST ${prefix}/finish`) {
      finished = true;
      return [201, { profile_id: 'profile-1' }];
    }
    return [404, {}];
  }, overrides);
}

/**
 * Drops the connection during some requests of one kind.
 *
 * To call before the home is shown, because the API client keeps the `fetch` it finds.
 *
 * @param key - `METHOD /path` of the requests; the path is the one under the enrollment, if any.
 * @param options - `received` is true if the server gets the request and only its reply is lost;
 *   `skip` requests go through before the `times` that fail.
 */
function dropConnection(key: string, { received = true, skip = 0, times = 1 } = {}) {
  const reachable = globalThis.fetch;
  let count = 0;
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(async (input) => {
      const { method, url } = input as Request;
      if (`${method} ${url.replace(backendUrl, '').replace(prefix, '')}` !== key) {
        return reachable(input);
      }
      count += 1;
      if (count <= skip || count > skip + times) {
        return reachable(input);
      }
      if (received) {
        await reachable(input);
      }
      throw new TypeError('Failed to fetch');
    }),
  );
}

let microphone: FakeMicrophone;

/** Shows the home of an admin with the door already shut. */
async function renderHome() {
  render(
    <I18nProvider>
      <Home
        client={createApiClient(backendUrl)}
        admin
        covered={false}
        onPreferences={() => undefined}
      />
    </I18nProvider>,
  );
  await pass(100);
}

function side(key: 'home.verification' | 'home.enrollment'): HTMLInputElement {
  return screen.getByRole<HTMLInputElement>('radio', { name: enMessages[key] });
}

/** Shows the home of an admin on the first step of the enrollment. */
async function openEnrollment() {
  await renderHome();
  fireEvent.click(side('home.enrollment'));
  await pass(0);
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

async function click(key: MessageKey) {
  fireEvent.click(screen.getByRole('button', { name: enMessages[key] }));
  await pass(100);
}

function offers(key: MessageKey): boolean {
  return screen.queryByRole('button', { name: enMessages[key] }) !== null;
}

function shows(text: string): boolean {
  return screen.queryByText(text) !== null;
}

function alertText(): string | null {
  return screen.getByRole('alert').textContent;
}

function nameField(): HTMLInputElement {
  return screen.getByRole<HTMLInputElement>('textbox');
}

/** Types a name and starts the enrollment. */
async function start(name = '  Ada Lovelace ') {
  fireEvent.change(nameField(), { target: { value: name } });
  await click('home.start');
}

async function recordAndContinue() {
  await hold();
  await click('enrollment.next');
}

/** Goes from the name to the explanation of the questions. */
async function reachExplanation() {
  await start();
  await recordAndContinue();
  await recordAndContinue();
}

/** Goes from the name to the last question. */
async function reachLastQuestion() {
  await reachExplanation();
  await click('enrollment.next');
  await recordAndContinue();
  expect(shows(lastQuestion)).toBe(true);
}

/** The marks around the door: `x` for a recording sent, `-` for one still to do. */
function marks(): string {
  return [...document.querySelectorAll('.ring path')]
    .map((mark) => (mark.hasAttribute('data-done') ? 'x' : '-'))
    .join('');
}

/** The paths of the requests received, without the start of the enrollment in them. */
function paths(sent: readonly SentRequest[]): string[] {
  return sent.map(({ path }) => path.replace(prefix, ''));
}

/** The clips received by the server, as `METHOD /path` under the enrollment. */
function uploads(sent: readonly SentRequest[]): string[] {
  return sent
    .filter(({ body }) => Array.isArray(body))
    .map(({ method, path }) => `${method} ${path.replace(prefix, '')}`);
}

/** The analysis of a clip in which only the text was computed. */
const heard = (text: string | null) => ({
  heard: text,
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
});

/** The titles of the clips in the analysis panel, from the top. */
const entries = () =>
  [...document.querySelectorAll('article')].map((entry) => entry.getAttribute('aria-label'));

/** Replaces the player of the browser and keeps every one created. */
function fakePlayers(): { pause: ReturnType<typeof vi.fn>; onended: (() => void) | null }[] {
  const players: { pause: ReturnType<typeof vi.fn>; onended: (() => void) | null }[] = [];
  vi.stubGlobal(
    'Audio',
    class {
      readonly pause = vi.fn();
      readonly play = () => Promise.resolve();
      onended: (() => void) | null = null;
      constructor(readonly src: string) {
        players.push(this);
      }
    },
  );
  let created = 0;
  URL.createObjectURL = vi.fn(() => `blob:${(created += 1)}`);
  URL.revokeObjectURL = vi.fn();
  return players;
}

beforeEach(() => {
  fakeBrowser();
  microphone = fakeMicrophone();
  localStorage.setItem(preferenceKeys.opening, 'off');
});

afterEach(() => {
  cleanup();
  dropMicrophone();
  restoreBrowser();
  localStorage.clear();
});

describe('Enrollment', () => {
  it('is chosen with the slider, which leaves once the enrollment starts', async () => {
    const sent = stubBackend();
    await renderHome();
    expect(side('home.verification').checked).toBe(true);

    fireEvent.click(side('home.enrollment'));
    expect(side('home.enrollment').checked).toBe(true);
    expect(shows(enMessages['home.enrollName'])).toBe(true);
    expect(shows(enMessages['home.alone'])).toBe(false);
    expect(marks()).toBe('');
    expect(sent).toEqual([]);

    await start();
    expect(screen.queryByRole('radio')).toBeNull();
    expect(offers('preferences.title')).toBe(false);
  });

  it('moves to the name when the door is held before the enrollment starts', async () => {
    stubBackend();
    await openEnrollment();
    await hold();

    expect(document.activeElement).toBe(nameField());
    expect(microphone.recorders).toHaveLength(0);
    // The browser gives the focus to what is clicked, unless it is told not to.
    expect(fireEvent.mouseDown(door())).toBe(false);
  });

  it('does not send an empty name', async () => {
    const sent = stubBackend();
    await openEnrollment();
    await start('   ');

    expect(alertText()).toBe(enMessages['enrollment.error.invalid_name']);
    expect(nameField().getAttribute('aria-invalid')).toBe('true');
    expect(sent).toEqual([]);

    fireEvent.change(nameField(), { target: { value: 'A' } });
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('goes through every step and sends each clip to its endpoint', async () => {
    localStorage.setItem(languageStorageKey, 'en');
    const sent = stubBackend();
    await openEnrollment();

    await start();
    expect(shows('Recording 1 of 2')).toBe(true);
    expect(marks()).toBe('----');
    expect(offers('enrollment.next')).toBe(false);
    await hold();
    expect(shows(enMessages['door.redo'])).toBe(true);
    // Nothing leaves the page until the person goes on.
    expect(sent).toHaveLength(1);
    await click('enrollment.next');
    expect(shows('Recording 2 of 2')).toBe(true);
    expect(marks()).toBe('x---');
    await recordAndContinue();

    expect(shows(enMessages['enrollment.questions.instructions'])).toBe(true);
    await click('enrollment.next');
    expect(shows('Question 1 of 2')).toBe(true);
    expect(shows(firstQuestion)).toBe(true);
    await recordAndContinue();
    expect(shows('Question 2 of 2')).toBe(true);
    expect(marks()).toBe('xxx-');
    await recordAndContinue();

    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);
    expect(marks()).toBe('xxxx');
    const clip = ['audio'];
    expect(sent).toEqual([
      { method: 'POST', path: '/enrollments', body: { name: 'Ada Lovelace', language: 'en' } },
      { method: 'POST', path: `${prefix}/voice`, body: clip },
      { method: 'POST', path: `${prefix}/voice`, body: clip },
      { method: 'POST', path: `${prefix}/answers/q07`, body: clip },
      { method: 'POST', path: `${prefix}/answers/q21`, body: clip },
      { method: 'POST', path: `${prefix}/finish`, body: null },
    ]);
  });

  it('enrolls in the language of the interface', async () => {
    localStorage.setItem(languageStorageKey, 'it');
    const sent = stubBackend();
    await renderHome();
    fireEvent.click(screen.getByRole('radio', { name: 'Registrazione' }));
    fireEvent.change(nameField(), { target: { value: 'Ada Lovelace' } });
    fireEvent.click(screen.getByRole('button', { name: 'Inizia' }));
    await pass(100);

    expect(sent[0]?.body).toEqual({ name: 'Ada Lovelace', language: 'it' });
  });

  it('finishes after the recordings of the name when there are no questions', async () => {
    const sent = stubBackend({}, []);
    await openEnrollment();
    await reachExplanation();

    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);
    expect(paths(sent)).toEqual(['/enrollments', '/voice', '/voice', '/finish']);
  });

  it('explains how to signal coercion before the questions and at the end', async () => {
    stubBackend();
    await openEnrollment();
    await reachExplanation();
    expect(shows(enMessages['enrollment.questions.coercion'])).toBe(true);

    await click('enrollment.next');
    await recordAndContinue();
    await recordAndContinue();
    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);
    expect(shows(enMessages['enrollment.questions.coercion'])).toBe(true);
  });

  it('shows each clip in the analysis, the latest first, until a new enrollment', async () => {
    const take: Reply = [200, { name_takes: 1, analysis: heard(null) }];
    stubBackend({
      [`POST ${prefix}/voice`]: [take, take],
      [`PUT ${prefix}/voice/1`]: [take],
      [`POST ${prefix}/answers/q07`]: [[200, { question_id: 'q07', analysis: heard('Maths.') }]],
      [`POST ${prefix}/answers/q21`]: [[200, { question_id: 'q21', analysis: heard('Attic.') }]],
    });
    await openEnrollment();
    await click('demo.live.title');
    await start();
    await recordAndContinue();
    expect(entries()).toEqual(['Name, recording 1']);
    await recordAndContinue();
    expect(entries()).toEqual(['Name, recording 2', 'Name, recording 1']);

    // A recording made again takes the place of the old one, and is the latest.
    await click('enrollment.back');
    await click('enrollment.back');
    await recordAndContinue();
    expect(entries()).toEqual(['Name, recording 1', 'Name, recording 2']);

    await click('enrollment.next');
    await click('enrollment.next');
    await recordAndContinue();
    expect(shows('Maths.')).toBe(true);
    await recordAndContinue();
    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);
    expect(entries()).toEqual([
      'Question 2',
      'Question 1',
      'Name, recording 1',
      'Name, recording 2',
    ]);

    await click('home.tryIt');
    expect(entries()).toEqual([]);
    expect(shows('Attic.')).toBe(false);
  });

  it('stops a clip at the longest length accepted by the server', async () => {
    stubBackend();
    await openEnrollment();
    await start();

    fireEvent.pointerDown(door(), { button: 0 });
    await pass(11000);
    expect(door().dataset.mode).toBe('recording');
    await pass(1500);
    expect(door().dataset.mode).toBe('idle');
    expect(offers('enrollment.next')).toBe(true);
  });

  it('shows the translated error of a refused name', async () => {
    stubBackend({
      'POST /enrollments': [[409, { code: 'profile_exists', message: 'Taken.' }]],
    });
    await openEnrollment();
    await start();

    expect(alertText()).toBe(enMessages['enrollment.error.profile_exists']);
    expect(nameField().value).toBe('  Ada Lovelace ');
  });

  it('stays on the same take when a clip is refused', async () => {
    stubBackend({
      [`POST ${prefix}/voice`]: [[422, { code: 'clip_silent', message: 'Silent.' }]],
    });
    await openEnrollment();
    await start();
    await recordAndContinue();

    expect(alertText()).toBe(enMessages['enrollment.error.clip_silent']);
    expect(shows('Recording 1 of 2')).toBe(true);
    expect(marks()).toBe('----');
    // The refused clip is of no use: another one is needed to go on.
    expect(offers('enrollment.next')).toBe(false);

    await recordAndContinue();
    expect(shows('Recording 2 of 2')).toBe(true);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('does not go on with a clip without a voice', async () => {
    const sent = stubBackend();
    await openEnrollment();
    await start();
    microphone.sample = 0;
    await hold();

    expect(alertText()).toBe(enMessages['door.unheard']);
    expect(offers('enrollment.next')).toBe(false);
    expect(offers('home.listen')).toBe(false);
    fireEvent.keyDown(document.body, { key: 'Enter' });
    await pass(100);
    expect(paths(sent)).toEqual(['/enrollments']);
  });

  it('stays on the last question when its answer is refused', async () => {
    const sent = stubBackend({
      [`POST ${prefix}/answers/q21`]: [[422, { code: 'answer_empty', message: 'Empty.' }]],
    });
    await openEnrollment();
    await reachLastQuestion();
    await recordAndContinue();

    expect(alertText()).toBe(enMessages['enrollment.error.answer_empty']);
    expect(shows(lastQuestion)).toBe(true);
    expect(paths(sent)).not.toContain('/finish');
  });

  it('replaces the answer the server already has when its reply was lost', async () => {
    const sent = stubBackend();
    dropConnection('POST /answers/q07');
    await openEnrollment();
    await reachExplanation();
    await click('enrollment.next');
    await recordAndContinue();
    expect(alertText()).toBe(enMessages['enrollment.error.generic']);
    expect(shows(firstQuestion)).toBe(true);
    expect(marks()).toBe('xx--');

    await recordAndContinue();
    expect(shows(lastQuestion)).toBe(true);
    expect(marks()).toBe('xxx-');
    await recordAndContinue();
    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);
    expect(uploads(sent).slice(2)).toEqual([
      'POST /answers/q07',
      'PUT /answers/q07',
      'POST /answers/q21',
    ]);
  });

  it('replaces the take the server already has when its reply was lost', async () => {
    const sent = stubBackend();
    dropConnection('POST /voice');
    await openEnrollment();
    await start();
    await recordAndContinue();
    expect(alertText()).toBe(enMessages['enrollment.error.generic']);
    expect(shows('Recording 1 of 2')).toBe(true);

    await recordAndContinue();
    expect(shows('Recording 2 of 2')).toBe(true);
    expect(marks()).toBe('x---');
    await recordAndContinue();
    expect(shows(enMessages['enrollment.questions.instructions'])).toBe(true);
    expect(uploads(sent)).toEqual(['POST /voice', 'PUT /voice/1', 'POST /voice']);
  });

  it('shows a clip once in the analysis after its reply was lost', async () => {
    const take: Reply = [200, { name_takes: 1, analysis: heard(null) }];
    stubBackend({ [`POST ${prefix}/voice`]: [take, take], [`PUT ${prefix}/voice/1`]: [take] });
    dropConnection('POST /voice');
    await openEnrollment();
    await click('demo.live.title');
    await start();
    await recordAndContinue();
    expect(entries()).toEqual([]);
    await recordAndContinue();
    expect(entries()).toEqual(['Name, recording 1']);
    await recordAndContinue();
    expect(entries()).toEqual(['Name, recording 2', 'Name, recording 1']);
  });

  it('counts the last take once after its reply was lost several times', async () => {
    const sent = stubBackend();
    dropConnection('POST /voice', { skip: 1 });
    dropConnection('PUT /voice/2', { times: 2 });
    await openEnrollment();
    await start();
    await recordAndContinue();
    for (let attempt = 0; attempt < 3; attempt += 1) {
      await recordAndContinue();
      expect(alertText()).toBe(enMessages['enrollment.error.generic']);
      expect(shows('Recording 2 of 2')).toBe(true);
    }

    await recordAndContinue();
    expect(shows(enMessages['enrollment.questions.instructions'])).toBe(true);
    expect(uploads(sent)).toEqual([
      'POST /voice',
      'POST /voice',
      'PUT /voice/2',
      'PUT /voice/2',
      'PUT /voice/2',
    ]);
  });

  it.each([
    ['take', 'POST /voice', 'PUT /voice/1'],
    ['answer', 'POST /answers/q07', 'PUT /answers/q07'],
  ])('sends as new the %s that never reached the server', async (step, add, replace) => {
    const sent = stubBackend();
    dropConnection(add, { received: false });
    await openEnrollment();
    if (step === 'take') {
      await start();
    } else {
      await reachExplanation();
      await click('enrollment.next');
    }
    await recordAndContinue();
    expect(alertText()).toBe(enMessages['enrollment.error.generic']);
    expect(uploads(sent)).not.toContain(add);

    await recordAndContinue();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(uploads(sent).slice(-2)).toEqual([replace, add]);
    expect(shows(step === 'take' ? 'Recording 2 of 2' : lastQuestion)).toBe(true);
  });

  it('remembers the lost reply while an earlier take is recorded again', async () => {
    const sent = stubBackend();
    dropConnection('POST /voice', { skip: 1 });
    dropConnection('PUT /voice/1');
    await openEnrollment();
    await start();
    await recordAndContinue();
    await recordAndContinue();

    await click('enrollment.back');
    await recordAndContinue();
    expect(alertText()).toBe(enMessages['enrollment.error.generic']);
    expect(shows('Recording 1 of 2')).toBe(true);
    await recordAndContinue();
    expect(shows('Recording 2 of 2')).toBe(true);
    await recordAndContinue();
    expect(shows(enMessages['enrollment.questions.instructions'])).toBe(true);
    expect(uploads(sent)).toEqual([
      'POST /voice',
      'POST /voice',
      'PUT /voice/1',
      'PUT /voice/1',
      'PUT /voice/2',
    ]);
  });

  it('offers to finish again when finishing fails', async () => {
    const down: Reply = [503, { code: 'storage_unavailable', message: 'Down.' }];
    const sent = stubBackend({ [`POST ${prefix}/finish`]: [down, down] });
    await openEnrollment();
    await reachLastQuestion();
    await recordAndContinue();
    expect(alertText()).toBe(enMessages['enrollment.error.storage_unavailable']);
    expect(marks()).toBe('xxxx');

    await click('enrollment.retry');
    expect(alertText()).toBe(enMessages['enrollment.error.storage_unavailable']);

    // Going back and on again also ends there, without sending the answer twice.
    await click('enrollment.back');
    expect(shows(lastQuestion)).toBe(true);
    await click('enrollment.next');
    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);
    expect(paths(sent).slice(-4)).toEqual(['/answers/q21', '/finish', '/finish', '/finish']);
  });

  it('says that the profile is stored when the reply to finish was lost', async () => {
    const sent = stubBackend();
    dropConnection('POST /finish');
    await openEnrollment();
    await reachLastQuestion();
    await recordAndContinue();
    expect(alertText()).toBe(enMessages['enrollment.error.generic']);

    await click('enrollment.retry');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(shows(enMessages['enrollment.done.unconfirmed'])).toBe(true);
    // The name could have been taken by somebody else: nothing is certain without an access.
    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(false);
    expect(marks()).toBe('xxxx');
    expect(paths(sent).slice(-3)).toEqual(['/finish', '/finish', '/enrollments']);
    expect(sent.at(-1)?.body).toEqual(sent[0]?.body);

    await click('home.tryIt');
    expect(side('home.verification').checked).toBe(true);
  });

  it('says it also when the last answer is recorded again instead of trying again', async () => {
    stubBackend();
    dropConnection('POST /finish');
    await openEnrollment();
    await reachLastQuestion();
    await recordAndContinue();
    await click('enrollment.back');
    await recordAndContinue();

    expect(screen.queryByRole('alert')).toBeNull();
    expect(shows(enMessages['enrollment.done.unconfirmed'])).toBe(true);
  });

  it('can try again when it cannot find out whether the profile is stored', async () => {
    stubBackend();
    dropConnection('POST /finish');
    dropConnection('POST /enrollments', { received: false, skip: 1 });
    await openEnrollment();
    await reachLastQuestion();
    await recordAndContinue();
    await click('enrollment.retry');
    expect(alertText()).toBe(enMessages['enrollment.error.generic']);
    expect(marks()).toBe('xxxx');

    await click('enrollment.retry');
    expect(shows(enMessages['enrollment.done.unconfirmed'])).toBe(true);
  });

  it('confirms the enrollment when finish never reached the server', async () => {
    const sent = stubBackend();
    dropConnection('POST /finish', { received: false });
    await openEnrollment();
    await reachLastQuestion();
    await recordAndContinue();
    await click('enrollment.retry');

    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);
    expect(paths(sent).filter((path) => path === '/enrollments')).toHaveLength(1);
  });

  it.each([
    ['before finish', false],
    ['after a finish that never reached the server', true],
  ])('says that the enrollment expired %s', async (_when, dropped) => {
    stubBackend({
      [`POST ${prefix}/finish`]: [[404, { code: 'enrollment_not_found', message: 'Gone.' }]],
    });
    if (dropped) {
      dropConnection('POST /finish', { received: false });
    }
    await openEnrollment();
    await reachLastQuestion();
    await recordAndContinue();
    if (dropped) {
      expect(alertText()).toBe(enMessages['enrollment.error.generic']);
      await click('enrollment.retry');
    }

    expect(alertText()).toBe(enMessages['enrollment.error.enrollment_not_found']);
    expect(marks()).toBe('');
    await start();
    expect(shows('Recording 1 of 2')).toBe(true);
    expect(marks()).toBe('----');
  });

  it('starts again when the server no longer knows the enrollment', async () => {
    stubBackend({
      [`POST ${prefix}/voice`]: [[404, { code: 'enrollment_not_found', message: 'Gone.' }]],
    });
    await openEnrollment();
    await start();
    await recordAndContinue();

    expect(alertText()).toBe(enMessages['enrollment.error.enrollment_not_found']);
    expect(nameField()).toBeDefined();
    expect(marks()).toBe('');
  });

  it('shows the generic error when the backend cannot be reached', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(() => Promise.reject(new TypeError('Failed to fetch'))),
    );
    await openEnrollment();
    await start();

    expect(alertText()).toBe(enMessages['enrollment.error.generic']);
  });

  it('keeps what was sent when going back, and does not send it twice', async () => {
    const sent = stubBackend();
    await openEnrollment();
    await reachLastQuestion();
    const before = sent.length;

    await click('enrollment.back');
    expect(shows(firstQuestion)).toBe(true);
    expect(shows(enMessages['door.redo'])).toBe(true);
    expect(marks()).toBe('xxx-');

    await click('enrollment.back');
    expect(shows(enMessages['enrollment.questions.instructions'])).toBe(true);
    await click('enrollment.back');
    expect(shows('Recording 2 of 2')).toBe(true);
    await click('enrollment.back');
    expect(shows('Recording 1 of 2')).toBe(true);

    for (let step = 0; step < 4; step += 1) {
      await click('enrollment.next');
    }
    expect(shows(lastQuestion)).toBe(true);
    expect(sent).toHaveLength(before);
    expect(offers('enrollment.next')).toBe(false);
  });

  it('replaces a take and an answer already sent, and keeps the ones after them', async () => {
    const sent = stubBackend();
    await openEnrollment();
    await reachLastQuestion();
    const before = sent.length;

    await click('enrollment.back');
    await hold();
    expect(sent).toHaveLength(before);
    await click('enrollment.next');
    expect(shows(lastQuestion)).toBe(true);
    expect(marks()).toBe('xxx-');

    for (let step = 0; step < 4; step += 1) {
      await click('enrollment.back');
    }
    expect(shows('Recording 1 of 2')).toBe(true);
    await recordAndContinue();
    expect(shows('Recording 2 of 2')).toBe(true);
    expect(marks()).toBe('xxx-');

    for (let step = 0; step < 3; step += 1) {
      await click('enrollment.next');
    }
    const clip = ['audio'];
    expect(sent.slice(before)).toEqual([
      { method: 'PUT', path: `${prefix}/answers/q07`, body: clip },
      { method: 'PUT', path: `${prefix}/voice/1`, body: clip },
    ]);
    await recordAndContinue();
    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);
    expect(paths(sent).slice(-2)).toEqual(['/answers/q21', '/finish']);
  });

  it('replaces the last answer after finishing failed, and finishes', async () => {
    const sent = stubBackend({
      [`POST ${prefix}/finish`]: [[503, { code: 'storage_unavailable', message: 'Down.' }]],
    });
    await openEnrollment();
    await reachLastQuestion();
    await recordAndContinue();
    await click('enrollment.back');
    await recordAndContinue();

    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);
    expect(sent.slice(-2).map(({ method, path }) => `${method} ${path}`)).toEqual([
      `PUT ${prefix}/answers/q21`,
      `POST ${prefix}/finish`,
    ]);
  });

  it('keeps the old clip when the new one is refused', async () => {
    const players = fakePlayers();
    const sent = stubBackend({
      [`PUT ${prefix}/voice/1`]: [[422, { code: 'clip_silent', message: 'Silent.' }]],
    });
    await openEnrollment();
    await start();
    const played = async () => {
      await click('home.listen');
      await click('home.stop');
      expect(players.length).toBeGreaterThan(0);
      return vi.mocked(URL.createObjectURL).mock.lastCall?.[0];
    };
    await hold();
    const old = await played();
    await click('enrollment.next');
    await click('enrollment.back');

    await hold();
    expect(await played()).not.toBe(old);
    await click('enrollment.next');
    expect(alertText()).toBe(enMessages['enrollment.error.clip_silent']);
    expect(shows('Recording 1 of 2')).toBe(true);
    expect(marks()).toBe('x---');
    expect(await played()).toBe(old);

    const before = sent.length;
    await click('enrollment.next');
    expect(shows('Recording 2 of 2')).toBe(true);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(sent).toHaveLength(before);

    // An accepted clip takes the place of the old one also when listening.
    await click('enrollment.back');
    await hold();
    const accepted = await played();
    await click('enrollment.next');
    await click('enrollment.back');
    expect(accepted).not.toBe(old);
    expect(await played()).toBe(accepted);
  });

  it('keeps the clip already sent after a press that is of no use', async () => {
    const sent = stubBackend();
    await openEnrollment();
    await start();
    await recordAndContinue();
    await click('enrollment.back');
    microphone.sample = 0;
    await hold();
    expect(alertText()).toBe(enMessages['door.unheard']);
    expect(offers('home.listen')).toBe(true);

    await click('enrollment.next');
    expect(shows('Recording 2 of 2')).toBe(true);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(paths(sent)).toEqual(['/enrollments', '/voice']);
  });

  it('starts again when the enrollment expired before replacing a clip', async () => {
    stubBackend({
      [`PUT ${prefix}/voice/1`]: [[404, { code: 'enrollment_not_found', message: 'Gone.' }]],
    });
    await openEnrollment();
    await start();
    await recordAndContinue();
    await click('enrollment.back');
    await recordAndContinue();

    expect(alertText()).toBe(enMessages['enrollment.error.enrollment_not_found']);
    expect(nameField()).toBeDefined();
    expect(marks()).toBe('');
  });

  it('drops a clip not sent yet when going back', async () => {
    stubBackend();
    await openEnrollment();
    await start();
    await recordAndContinue();
    await hold();
    await click('enrollment.back');
    await click('enrollment.next');

    expect(shows('Recording 2 of 2')).toBe(true);
    expect(offers('home.listen')).toBe(false);
    expect(offers('enrollment.next')).toBe(false);
  });

  it('hides the marks at the name, and resumes only with the same name', async () => {
    const sent = stubBackend();
    await openEnrollment();
    await start();
    await recordAndContinue();
    await click('enrollment.back');
    await click('enrollment.back');
    expect(nameField().value).toBe('  Ada Lovelace ');
    expect(marks()).toBe('');

    await click('home.start');
    expect(shows('Recording 1 of 2')).toBe(true);
    expect(marks()).toBe('x---');
    expect(paths(sent)).toEqual(['/enrollments', '/voice']);

    await click('enrollment.back');
    await start('Grace Hopper');
    expect(marks()).toBe('----');
    expect(offers('home.listen')).toBe(false);
    expect(sent.at(-1)?.body).toEqual({ name: 'Grace Hopper', language: 'en' });
  });

  it('goes on with Enter, up to the verification', async () => {
    const sent = stubBackend();
    await openEnrollment();
    await start();
    const enter = async () => {
      fireEvent.keyDown(document.body, { key: 'Enter' });
      await pass(100);
    };
    await enter();
    expect(paths(sent)).toEqual(['/enrollments']);

    await hold();
    await enter();
    await hold();
    // The door does not use Enter, the other buttons do.
    fireEvent.keyDown(screen.getByRole('button', { name: enMessages['enrollment.back'] }), {
      key: 'Enter',
    });
    await pass(100);
    expect(shows('Recording 2 of 2')).toBe(true);
    fireEvent.keyDown(door(), { key: 'Enter' });
    await pass(100);
    expect(shows(enMessages['enrollment.questions.instructions'])).toBe(true);

    await enter();
    await hold();
    await enter();
    await hold();
    await enter();
    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);

    await enter();
    expect(side('home.verification').checked).toBe(true);
    expect(shows(enMessages['door.holdName'])).toBe(true);
    fireEvent.click(side('home.enrollment'));
    expect(nameField().value).toBe('');
  });

  it('plays the clip of each step, until the enrollment ends', async () => {
    const players = fakePlayers();
    stubBackend();
    await openEnrollment();
    await start();
    expect(offers('home.listen')).toBe(false);
    await hold();

    await click('home.listen');
    await click('home.stop');
    expect(players[0]?.pause).toHaveBeenCalledOnce();
    expect(URL.revokeObjectURL).toHaveBeenLastCalledWith('blob:1');

    await click('home.listen');
    players[1]?.onended?.();
    await pass(0);
    expect(offers('home.listen')).toBe(true);

    // Recording again stops the clip that is playing.
    await click('home.listen');
    await hold();
    expect(players[2]?.pause).toHaveBeenCalledOnce();

    await click('enrollment.next');
    expect(offers('home.listen')).toBe(false);
    await click('enrollment.back');
    await click('home.listen');
    await click('enrollment.next');
    expect(players[3]?.pause).toHaveBeenCalledOnce();

    await recordAndContinue();
    await click('enrollment.next');
    await recordAndContinue();
    await recordAndContinue();
    expect(shows(enMessages['enrollment.done.confirmation'])).toBe(true);
    expect(offers('home.listen')).toBe(false);
    expect(URL.revokeObjectURL).toHaveBeenCalledTimes(players.length);
  });
});
