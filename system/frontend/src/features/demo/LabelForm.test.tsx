import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from '../../api/client.ts';
import { enMessages } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { LabelForm } from './index.ts';

// Node.js refuses relative addresses outside a page, so the tests give the client a full one.
const backendUrl = 'http://127.0.0.1:8000/api';

const sessionId = 'session-1';

/** A label request received by the fake backend. */
interface SentLabel {
  readonly path: string;
  readonly body: unknown;
}

/**
 * Replaces `fetch` with a backend answering the label endpoint.
 *
 * @param status - Status of every reply.
 * @returns Every request received, in order.
 */
function stubLabel(status = 200): SentLabel[] {
  const sent: SentLabel[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      const body: unknown = await request.json();
      sent.push({ path: new URL(request.url).pathname, body });
      const reply =
        status === 200
          ? { session_id: sessionId, ...(body as object) }
          : { code: 'step_out_of_order', message: 'Too early.' };
      return Response.json(reply, { status });
    }),
  );
  return sent;
}

function renderForm() {
  render(
    <I18nProvider>
      <LabelForm client={createApiClient(backendUrl)} sessionId={sessionId} />
    </I18nProvider>,
  );
}

function sendButton(): HTMLButtonElement {
  return screen.getByRole('button', { name: enMessages['demo.label.send'] });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('LabelForm', () => {
  it('asks who was really speaking and offers every choice', () => {
    stubLabel();
    renderForm();

    expect(screen.getByRole('group', { name: enMessages['demo.label.question'] })).toBeDefined();
    expect(screen.getAllByRole('radio')).toHaveLength(5);
    expect(sendButton().disabled).toBe(true);
  });

  it('sends the label of the chosen answer to the session', async () => {
    const sent = stubLabel();
    renderForm();

    fireEvent.click(screen.getByLabelText(enMessages['demo.label.enrolledImpostor']));
    fireEvent.click(sendButton());

    // The progress message has the same role, so wait for the final text before reading the role.
    await screen.findByText(enMessages['demo.label.saved']);
    expect(screen.getByRole('status').textContent).toBe(enMessages['demo.label.saved']);
    expect(sent).toEqual([
      { path: `/api/sessions/${sessionId}/label`, body: { true_label: 'impostor' } },
    ]);
  });

  it('lets the operator correct the label', async () => {
    const sent = stubLabel();
    renderForm();

    fireEvent.click(screen.getByLabelText(enMessages['demo.label.genuine']));
    fireEvent.click(sendButton());
    await screen.findByText(enMessages['demo.label.saved']);
    fireEvent.click(screen.getByLabelText(enMessages['demo.label.clone']));
    expect(screen.queryByText(enMessages['demo.label.saved'])).toBeNull();
    fireEvent.click(sendButton());
    await screen.findByText(enMessages['demo.label.saved']);

    expect(sent.map((request) => request.body)).toEqual([
      { true_label: 'genuine' },
      { true_label: 'clone' },
    ]);
  });

  it('says when the label could not be stored', async () => {
    stubLabel(409);
    renderForm();

    fireEvent.click(screen.getByLabelText(enMessages['demo.label.replay']));
    fireEvent.click(sendButton());

    expect((await screen.findByRole('alert')).textContent).toBe(enMessages['demo.label.error']);
  });

  it('says when the backend cannot be reached', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(() => Promise.reject(new TypeError('Failed to fetch'))),
    );
    renderForm();

    fireEvent.click(screen.getByLabelText(enMessages['demo.label.outsideImpostor']));
    fireEvent.click(sendButton());

    expect((await screen.findByRole('alert')).textContent).toBe(enMessages['demo.label.error']);
  });
});
