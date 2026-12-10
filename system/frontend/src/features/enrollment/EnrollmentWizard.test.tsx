import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from '../../api/client.ts';
import { enMessages } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { EnrollmentWizard } from './index.ts';

// The microphone is replaced by a button handing over a fixed clip: the recorder has its own tests.
vi.mock('../../components/Recorder/index.ts', () => ({
  Recorder: ({ onRecorded }: { onRecorded: (clip: Blob) => void }) => (
    <button type="button" onClick={() => onRecorded(new Blob(['clip'], { type: 'audio/webm' }))}>
      fake-record
    </button>
  ),
}));

// Node.js refuses relative addresses outside a page, so the tests give the client a full one.
const backendUrl = 'http://127.0.0.1:8000/api';

const enrollmentId = 'enr-1';

const questions = [
  { id: 'q07', text: 'What was your favourite subject in primary school?' },
  { id: 'q21', text: 'Which room of your childhood home did you like most?' },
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
 * Lists the fields of a multipart body; file fields are given as `file`.
 *
 * The body is read as text because the Blob of jsdom reaches the Node.js `Request` without its
 * bytes, which makes `Request.formData()` fail; a browser sends the real clip.
 */
function multipartFields(text: string, boundary: string): Record<string, string> {
  const fields: Record<string, string> = {};
  for (const part of text.split(`--${boundary}`)) {
    const header = /name="(\w+)"(; filename=)?/.exec(part);
    if (header?.[1] !== undefined) {
      const value = part.slice(part.indexOf('\r\n\r\n') + 4).replace(/\r\n$/, '');
      fields[header[1]] = header[2] === undefined ? value : 'file';
    }
  }
  return fields;
}

/** Reads a request body: JSON as an object, multipart forms as their fields. */
async function readBody(request: Request): Promise<unknown> {
  const text = await request.text();
  const boundary = /^multipart\/form-data; boundary=(.+)$/.exec(
    request.headers.get('content-type') ?? '',
  )?.[1];
  if (boundary !== undefined) {
    return multipartFields(text, boundary);
  }
  return text === '' ? null : JSON.parse(text);
}

/**
 * Replaces `fetch` with a fake backend answering the enrollment endpoints.
 *
 * @param overrides - Replies for `METHOD /path` keys, each used once before the default reply.
 * @returns Every request received, in order.
 */
function stubBackend(overrides: Readonly<Record<string, Reply[]>> = {}): SentRequest[] {
  const sent: SentRequest[] = [];
  const queued = new Map(Object.entries(overrides).map(([key, replies]) => [key, [...replies]]));
  let nameTakes = 0;
  const defaultReply = (key: string): Reply => {
    const prefix = `/enrollments/${enrollmentId}`;
    if (key === 'POST /enrollments') {
      return [
        201,
        {
          enrollment_id: enrollmentId,
          question_ids: questions.map((question) => question.id),
          questions,
          min_name_takes: 2,
          max_name_takes: 3,
        },
      ];
    }
    if (key === `POST ${prefix}/voice`) {
      nameTakes += 1;
      return [200, { name_takes: nameTakes }];
    }
    const answer = new RegExp(`^POST ${prefix}/answers/(\\w+)$`).exec(key);
    if (answer !== null) {
      return [200, { question_id: answer[1] }];
    }
    if (key === `POST ${prefix}/finish`) {
      return [201, { profile_id: 'profile-1' }];
    }
    return [404, {}];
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

function renderWizard() {
  render(
    <I18nProvider>
      <EnrollmentWizard client={createApiClient(backendUrl)} />
    </I18nProvider>,
  );
}

function click(name: string) {
  fireEvent.click(screen.getByRole('button', { name }));
}

/** Records a clip with the fake recorder and presses Next. */
function recordAndContinue() {
  click('fake-record');
  click(enMessages['enrollment.next']);
}

/** Fills the first step and starts the enrollment. */
async function startEnrollment(name = '  Ada Lovelace ') {
  fireEvent.change(screen.getByLabelText(enMessages['enrollment.name.label']), {
    target: { value: name },
  });
  click(enMessages['enrollment.name.start']);
  await screen.findByText(enMessages['enrollment.voice.instructions']);
}

/** Records the two name takes and the two answers, reaching the duress step. */
async function reachDuressStep() {
  await startEnrollment();
  recordAndContinue();
  await screen.findByText('Recording 2 of 2');
  recordAndContinue();
  await screen.findByText(questions[0]?.text ?? '');
  recordAndContinue();
  await screen.findByText(questions[1]?.text ?? '');
  recordAndContinue();
  await screen.findByText(enMessages['enrollment.duress.explanation']);
}

function currentStep(): string | null {
  return document.querySelector('[aria-current="step"]')?.textContent ?? null;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('EnrollmentWizard', () => {
  it('starts on the name step with its progress', () => {
    stubBackend();
    renderWizard();

    expect(screen.getByText('Step 1 of 5')).toBeDefined();
    expect(currentStep()).toBe(enMessages['enrollment.step.name']);
  });

  it('does not send an empty name', () => {
    const sent = stubBackend();
    renderWizard();

    click(enMessages['enrollment.name.start']);

    expect(screen.getByRole('alert').textContent).toBe(enMessages['enrollment.error.invalid_name']);
    expect(sent).toEqual([]);
  });

  it('goes through every step and sends each clip to its endpoint', async () => {
    const sent = stubBackend();
    renderWizard();

    fireEvent.change(screen.getByLabelText(enMessages['language.label']), {
      target: { value: 'it' },
    });
    await startEnrollment();
    expect(screen.getByText('Step 2 of 5')).toBeDefined();
    expect(screen.getByText('Recording 1 of 2')).toBeDefined();
    expect(
      (screen.getByRole('button', { name: enMessages['enrollment.next'] }) as HTMLButtonElement)
        .disabled,
    ).toBe(true);

    recordAndContinue();
    await screen.findByText('Recording 2 of 2');
    recordAndContinue();

    expect(await screen.findByText(questions[0]?.text ?? '')).toBeDefined();
    expect(currentStep()).toBe(enMessages['enrollment.step.questions']);
    expect(screen.getByText('Question 1 of 2')).toBeDefined();
    recordAndContinue();
    await screen.findByText('Question 2 of 2');
    recordAndContinue();

    await screen.findByText(enMessages['enrollment.duress.explanation']);
    fireEvent.click(screen.getByLabelText(questions[1]?.text ?? ''));
    click(enMessages['enrollment.duress.record']);
    recordAndContinue();

    expect(await screen.findByText(enMessages['enrollment.done.confirmation'])).toBeDefined();
    expect(currentStep()).toBe(enMessages['enrollment.step.done']);
    const clip = { audio: 'file' };
    const prefix = `/enrollments/${enrollmentId}`;
    expect(sent).toEqual([
      { method: 'POST', path: '/enrollments', body: { name: 'Ada Lovelace', language: 'it' } },
      { method: 'POST', path: `${prefix}/voice`, body: clip },
      { method: 'POST', path: `${prefix}/voice`, body: clip },
      { method: 'POST', path: `${prefix}/answers/q07`, body: { ...clip, is_duress: 'false' } },
      { method: 'POST', path: `${prefix}/answers/q21`, body: { ...clip, is_duress: 'false' } },
      { method: 'POST', path: `${prefix}/answers/q21`, body: { ...clip, is_duress: 'true' } },
      { method: 'POST', path: `${prefix}/finish`, body: null },
    ]);
  });

  it('finishes without a duress answer when the person skips it', async () => {
    const sent = stubBackend();
    renderWizard();
    await reachDuressStep();

    click(enMessages['enrollment.duress.skip']);

    expect(await screen.findByText(enMessages['enrollment.done.confirmation'])).toBeDefined();
    expect(sent.filter((request) => request.body === null).map((request) => request.path)).toEqual([
      `/enrollments/${enrollmentId}/finish`,
    ]);
    expect(sent.some((request) => JSON.stringify(request.body).includes('"true"'))).toBe(false);
  });

  it('lets the person go back from recording the duress answer', async () => {
    stubBackend();
    renderWizard();
    await reachDuressStep();

    click(enMessages['enrollment.duress.record']);
    click(enMessages['enrollment.back']);

    expect(screen.getByText(enMessages['enrollment.duress.explanation'])).toBeDefined();
  });

  it('shows the translated error of a refused name', async () => {
    stubBackend({
      'POST /enrollments': [[409, { code: 'profile_exists', message: 'Taken.' }]],
    });
    renderWizard();

    fireEvent.change(screen.getByLabelText(enMessages['enrollment.name.label']), {
      target: { value: 'Ada Lovelace' },
    });
    click(enMessages['enrollment.name.start']);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['enrollment.error.profile_exists']);
    expect(currentStep()).toBe(enMessages['enrollment.step.name']);
  });

  it('stays on the same take when a clip is refused', async () => {
    stubBackend({
      [`POST /enrollments/${enrollmentId}/voice`]: [
        [422, { code: 'clip_silent', message: 'Silent.' }],
      ],
    });
    renderWizard();
    await startEnrollment();

    recordAndContinue();

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['enrollment.error.clip_silent']);
    expect(screen.getByText('Recording 1 of 2')).toBeDefined();

    click(enMessages['enrollment.next']);
    expect(await screen.findByText('Recording 2 of 2')).toBeDefined();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows the duress error and keeps the person on the duress step', async () => {
    stubBackend({
      [`POST /enrollments/${enrollmentId}/answers/q07`]: [
        [200, { question_id: 'q07' }],
        [422, { code: 'duress_matches_answer', message: 'Same.' }],
      ],
    });
    renderWizard();
    await reachDuressStep();

    click(enMessages['enrollment.duress.record']);
    recordAndContinue();

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['enrollment.error.duress_matches_answer']);
    expect(currentStep()).toBe(enMessages['enrollment.step.duress']);
  });

  it('offers to finish again when finishing fails', async () => {
    const sent = stubBackend({
      [`POST /enrollments/${enrollmentId}/finish`]: [
        [503, { code: 'storage_unavailable', message: 'Down.' }],
      ],
    });
    renderWizard();
    await reachDuressStep();

    click(enMessages['enrollment.duress.skip']);
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['enrollment.error.storage_unavailable']);

    click(enMessages['enrollment.retry']);
    expect(await screen.findByText(enMessages['enrollment.done.confirmation'])).toBeDefined();
    expect(sent.filter((request) => request.path.endsWith('/finish'))).toHaveLength(2);
  });

  it('starts again when the server no longer knows the enrollment', async () => {
    stubBackend({
      [`POST /enrollments/${enrollmentId}/voice`]: [
        [404, { code: 'enrollment_not_found', message: 'Gone.' }],
      ],
    });
    renderWizard();
    await startEnrollment();

    recordAndContinue();

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['enrollment.error.enrollment_not_found']);
    expect(currentStep()).toBe(enMessages['enrollment.step.name']);
    expect(screen.getByLabelText(enMessages['enrollment.name.label'])).toBeDefined();
  });

  it('shows the generic error when the backend cannot be reached', async () => {
    stubBackend();
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(() => Promise.reject(new TypeError('Failed to fetch'))),
    );
    renderWizard();

    fireEvent.change(screen.getByLabelText(enMessages['enrollment.name.label']), {
      target: { value: 'Ada Lovelace' },
    });
    click(enMessages['enrollment.name.start']);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['enrollment.error.generic']);
  });
});
