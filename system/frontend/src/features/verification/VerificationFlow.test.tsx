import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from '../../api/client.ts';
import { enMessages } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { VerificationFlow } from './index.ts';

// The microphone is replaced by a button handing over a fixed clip: the recorder has its own tests.
vi.mock('../../components/Recorder/index.ts', () => ({
  Recorder: ({
    maxDurationSeconds,
    onRecorded,
  }: {
    maxDurationSeconds: number;
    onRecorded: (clip: Blob) => void;
  }) => (
    <button
      type="button"
      data-max={maxDurationSeconds}
      onClick={() => onRecorded(new Blob(['clip'], { type: 'audio/webm' }))}
    >
      fake-record
    </button>
  ),
}));

// Node.js refuses relative addresses outside a page, so the tests give the client a full one.
const backendUrl = 'http://127.0.0.1:8000/api';

const sessionId = 'session-1';
const prefix = `/sessions/${sessionId}`;

const questions = [
  'What was your favourite subject in primary school?',
  'Which room of your childhood home did you like most?',
];

/** A request received by the fake backend. */
interface SentRequest {
  readonly method: string;
  readonly path: string;
  readonly body: unknown;
}

/** Status and JSON body the fake backend answers with. */
type Reply = readonly [number, unknown];

/**
 * Reads a request body: JSON as an object, a multipart form as the names of its fields.
 *
 * The body is read as text because the Blob of jsdom reaches the Node.js `Request` without its
 * bytes, which makes `Request.formData()` fail; a browser sends the real clip.
 */
async function readBody(request: Request): Promise<unknown> {
  const text = await request.text();
  if ((request.headers.get('content-type') ?? '').startsWith('multipart/form-data')) {
    return [...text.matchAll(/\bname="(\w+)"/g)].map((match) => match[1]);
  }
  return text === '' ? null : JSON.parse(text);
}

/**
 * Replaces `fetch` with a fake backend answering the verification endpoints.
 *
 * @param outcome - Decision returned for the digits.
 * @param overrides - Replies for `METHOD /path` keys, each used once before the default reply.
 * @returns Every request received, in order.
 */
function stubBackend(
  outcome = 'accept',
  overrides: Readonly<Record<string, Reply[]>> = {},
): SentRequest[] {
  const sent: SentRequest[] = [];
  const queued = new Map(Object.entries(overrides).map(([key, replies]) => [key, [...replies]]));
  let answered = 0;
  const defaultReply = (key: string): Reply => {
    switch (key) {
      case 'POST /sessions':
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
        return [200, { digits: '583920', timeout_s: 10 }];
      case `POST ${prefix}/digits`:
        return [200, { outcome }];
      default:
        return [404, {}];
    }
  };
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      const path = new URL(request.url).pathname.replace(/^\/api/, '');
      sent.push({ method: request.method, path, body: await readBody(request) });
      const key = `${request.method} ${path}`;
      const [status, body] = queued.get(key)?.shift() ?? defaultReply(key);
      return Response.json(body, { status });
    }),
  );
  return sent;
}

function renderFlow() {
  render(
    <I18nProvider>
      <VerificationFlow client={createApiClient(backendUrl)} />
    </I18nProvider>,
  );
}

function click(name: string) {
  fireEvent.click(screen.getByRole('button', { name }));
}

/** Records a clip with the fake recorder and presses Next. */
function recordAndContinue() {
  click('fake-record');
  click(enMessages['verification.next']);
}

/** Confirms being alone and waits for the name step. */
async function startSession() {
  click(enMessages['verification.alone.confirm']);
  await screen.findByText(enMessages['verification.name.instructions']);
}

/** Goes from the start to the screen of the digits. */
async function reachDigits() {
  await startSession();
  recordAndContinue();
  await screen.findByText(questions[0] ?? '');
  recordAndContinue();
  await screen.findByText(questions[1] ?? '');
  recordAndContinue();
  await screen.findByText('Digits to repeat: 583920');
}

function currentStep(): string | null {
  return document.querySelector('[aria-current="step"]')?.textContent ?? null;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('VerificationFlow', () => {
  it('asks the person to be alone before anything is sent', () => {
    const sent = stubBackend();
    renderFlow();

    expect(screen.getByText(enMessages['verification.alone.notice'])).toBeDefined();
    expect(screen.queryByText('fake-record')).toBeNull();
    expect(sent).toEqual([]);
  });

  it('goes through every step and sends each clip to its endpoint', async () => {
    const sent = stubBackend();
    renderFlow();

    fireEvent.change(screen.getByLabelText(enMessages['language.label']), {
      target: { value: 'it' },
    });
    await startSession();
    expect(screen.getByText('Step 1 of 4')).toBeDefined();
    expect(currentStep()).toBe(enMessages['verification.step.name']);
    expect(screen.getByText('fake-record').dataset['max']).toBe('12');
    expect(
      (screen.getByRole('button', { name: enMessages['verification.next'] }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);

    recordAndContinue();
    expect(await screen.findByText(questions[0] ?? '')).toBeDefined();
    expect(currentStep()).toBe(enMessages['verification.step.questions']);
    expect(screen.getByRole('timer').textContent).toBe('20 seconds left');

    recordAndContinue();
    expect(await screen.findByText(questions[1] ?? '')).toBeDefined();
    recordAndContinue();

    expect(await screen.findByText('Digits to repeat: 583920')).toBeDefined();
    expect(currentStep()).toBe(enMessages['verification.step.digits']);
    expect(screen.getByRole('timer').textContent).toBe('10 seconds left');

    recordAndContinue();
    expect(await screen.findByText(enMessages['verification.result.accepted'])).toBeDefined();
    expect(currentStep()).toBe(enMessages['verification.step.result']);

    const clip = ['audio'];
    expect(sent).toEqual([
      { method: 'POST', path: '/sessions', body: { language: 'it' } },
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

  it('shows an alarm exactly as an acceptance', async () => {
    stubBackend('alarm');
    renderFlow();
    await reachDigits();
    recordAndContinue();
    await screen.findByText(enMessages['verification.result.accepted']);
    const alarmScreen = document.body.innerHTML;
    cleanup();

    stubBackend('accept');
    renderFlow();
    await reachDigits();
    recordAndContinue();
    await screen.findByText(enMessages['verification.result.accepted']);

    expect(document.body.innerHTML).toBe(alarmScreen);
  });

  it('shows the rejection and lets the person start again', async () => {
    stubBackend('reject');
    renderFlow();
    await reachDigits();

    recordAndContinue();
    expect(await screen.findByText(enMessages['verification.result.rejected'])).toBeDefined();

    click(enMessages['verification.restart']);
    expect(screen.getByText(enMessages['verification.alone.notice'])).toBeDefined();
  });

  it('stays on the same step when a clip is refused', async () => {
    stubBackend('accept', {
      [`POST ${prefix}/name`]: [[422, { code: 'name_not_recognized', message: 'No name.' }]],
    });
    renderFlow();
    await startSession();

    recordAndContinue();

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['verification.error.name_not_recognized']);
    expect(currentStep()).toBe(enMessages['verification.step.name']);

    click(enMessages['verification.next']);
    expect(await screen.findByText(questions[0] ?? '')).toBeDefined();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('goes back to the start when the session expires', async () => {
    stubBackend('accept', {
      [`POST ${prefix}/answer`]: [[410, { code: 'session_expired', message: 'Expired.' }]],
    });
    renderFlow();
    await startSession();
    recordAndContinue();
    await screen.findByText(questions[0] ?? '');

    recordAndContinue();

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['verification.error.session_expired']);
    expect(screen.getByText(enMessages['verification.alone.notice'])).toBeDefined();
  });

  it('offers to fetch the question again when it could not be loaded', async () => {
    const sent = stubBackend('accept', {
      [`GET ${prefix}/question`]: [[503, { code: 'storage_unavailable', message: 'Down.' }]],
    });
    renderFlow();
    await startSession();

    recordAndContinue();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['verification.error.storage_unavailable']);

    click(enMessages['verification.retry']);
    expect(await screen.findByText(questions[0] ?? '')).toBeDefined();
    expect(sent.filter((request) => request.path.endsWith('/question'))).toHaveLength(2);
  });

  it('offers to fetch the digits again when they could not be loaded', async () => {
    stubBackend('accept', {
      [`GET ${prefix}/challenge`]: [[503, { code: 'internal_error', message: 'Oops.' }]],
    });
    renderFlow();
    await startSession();
    recordAndContinue();
    await screen.findByText(questions[0] ?? '');
    recordAndContinue();
    await screen.findByText(questions[1] ?? '');
    recordAndContinue();

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['verification.error.internal_error']);
    expect(currentStep()).toBe(enMessages['verification.step.digits']);

    click(enMessages['verification.retry']);
    expect(await screen.findByText('Digits to repeat: 583920')).toBeDefined();
  });

  it('shows no demo panel when the decision comes without demo details', async () => {
    stubBackend('accept');
    renderFlow();
    await reachDigits();

    recordAndContinue();
    await screen.findByText(enMessages['verification.result.accepted']);

    expect(screen.queryByText(enMessages['demo.title'])).toBeNull();
    expect(screen.queryByText(enMessages['demo.label.question'])).toBeNull();
  });

  it('shows the demo panel with the result and sends who was really speaking', async () => {
    const demo = {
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
    const thresholds = { t_final: 0.5, t_high: 0.7, t_low: 0.35, t_voice: 0.5 };
    const sent = stubBackend('accept', {
      [`POST ${prefix}/digits`]: [[200, { outcome: 'accept', demo }]],
      'GET /admin/settings': [[200, { demo_mode: true, thresholds }]],
      [`POST ${prefix}/label`]: [[200, { session_id: sessionId, true_label: 'replay' }]],
    });
    renderFlow();
    await reachDigits();

    recordAndContinue();
    expect(await screen.findByText(enMessages['verification.result.accepted'])).toBeDefined();
    expect(screen.getByRole('heading', { name: enMessages['demo.title'] })).toBeDefined();
    expect(screen.getByText('Questions answered correctly: 2 of 2')).toBeDefined();
    expect(await screen.findByText(enMessages['demo.tLow'])).toBeDefined();

    fireEvent.click(screen.getByLabelText(enMessages['demo.label.replay']));
    click(enMessages['demo.label.send']);

    expect(await screen.findByText(enMessages['demo.label.saved'])).toBeDefined();
    expect(sent.at(-1)).toEqual({
      method: 'POST',
      path: `${prefix}/label`,
      body: { true_label: 'replay' },
    });
  });

  it('shows the generic error when the backend cannot be reached', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(() => Promise.reject(new TypeError('Failed to fetch'))),
    );
    renderFlow();

    click(enMessages['verification.alone.confirm']);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['verification.error.generic']);
    expect(screen.getByText(enMessages['verification.alone.notice'])).toBeDefined();
  });

  it('shows the server error when the backend fails without an error code', async () => {
    // An unhandled exception in the backend answers with plain text and no `code`.
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(() =>
        Promise.resolve(new Response('Internal Server Error', { status: 500 })),
      ),
    );
    renderFlow();

    click(enMessages['verification.alone.confirm']);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['verification.error.internal_error']);
    expect(screen.getByText(enMessages['verification.alone.notice'])).toBeDefined();
  });
});
