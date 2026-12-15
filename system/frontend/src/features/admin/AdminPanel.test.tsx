import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from '../../api/client.ts';
import { enMessages } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { AdminPanel } from './index.ts';

// Node.js refuses relative addresses outside a page, so the tests give the client a full one.
const backendUrl = 'http://127.0.0.1:8000/api';

const settings = {
  asr_engine: 'faster_whisper',
  available_engines: ['faster_whisper', 'mlx_whisper'],
  demo_mode: false,
  profile: 'fake',
  thresholds: { t_low: 0.35, t_high: 0.7, t_final: 0.55, t_voice: 0.5 },
};

const users = [
  { id: 'id-ada', language: 'en', name: 'ada lovelace' },
  { id: 'id-mario', language: 'it', name: 'mario rossi' },
];

/** A request received by the fake backend. */
interface SentRequest {
  readonly method: string;
  readonly path: string;
  readonly body: unknown;
}

/** Status and JSON body the fake backend answers with. */
type Reply = readonly [number, unknown];

/** Body standing for no body at all, sent with `Content-Length: 0` like a bare proxy error. */
const emptyBody = Symbol('empty body');

/** A server failure answered with no body, which the client reports without an error value. */
const emptyServerError: Reply = [502, emptyBody];

/**
 * Replaces `fetch` with a fake backend answering the admin endpoints.
 *
 * @param overrides - Replies for `METHOD /path` keys, used instead of the default successful ones.
 * @returns Every request received, in order.
 */
function stubBackend(overrides: Readonly<Record<string, Reply>> = {}): SentRequest[] {
  const sent: SentRequest[] = [];
  const defaults: Record<string, Reply> = {
    'GET /admin/settings': [200, settings],
    'GET /admin/users': [200, { users }],
    'DELETE /admin/users/id-ada': [200, { id: 'id-ada' }],
    'PUT /admin/asr-engine': [
      200,
      { engine: 'mlx_whisper', available_engines: settings.available_engines },
    ],
    'PUT /admin/demo-mode': [200, { enabled: true }],
    'PUT /admin/thresholds': [200, { t_low: 0.3, t_high: 0.8, t_final: 0.6, t_voice: 0.4 }],
  };
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(async (input) => {
      const request = input as Request;
      const path = new URL(request.url).pathname.replace(/^\/api/, '');
      const text = await request.text();
      sent.push({ method: request.method, path, body: text === '' ? null : JSON.parse(text) });
      const key = `${request.method} ${path}`;
      const [status, body] = overrides[key] ?? defaults[key] ?? [404, {}];
      if (body === emptyBody) {
        return new Response(null, { status, headers: { 'Content-Length': '0' } });
      }
      return Response.json(body, { status });
    }),
  );
  return sent;
}

function renderPanel() {
  render(
    <I18nProvider>
      <AdminPanel client={createApiClient(backendUrl)} />
    </I18nProvider>,
  );
}

/** Delete button of the first user in the table. */
function firstDeleteButton(): HTMLElement {
  const [button] = screen.getAllByRole('button', { name: enMessages['admin.users.delete'] });
  if (button === undefined) {
    throw new Error('The user table has no delete button.');
  }
  return button;
}

function writes(sent: readonly SentRequest[]): SentRequest[] {
  return sent.filter((request) => request.method !== 'GET');
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('AdminPanel', () => {
  it('lists the users once loaded', async () => {
    stubBackend();
    renderPanel();

    expect(screen.getByText(enMessages['admin.loading'])).toBeDefined();
    expect(await screen.findByText('ada lovelace')).toBeDefined();
    expect(screen.getByText('mario rossi')).toBeDefined();
    expect(screen.getByText(enMessages['language.it'])).toBeDefined();
  });

  it('says so when nobody is enrolled', async () => {
    stubBackend({ 'GET /admin/users': [200, { users: [] }] });
    renderPanel();

    expect(await screen.findByText(enMessages['admin.users.empty'])).toBeDefined();
  });

  it('shows the translated error when loading fails', async () => {
    stubBackend({
      'GET /admin/users': [503, { code: 'storage_unavailable', message: 'Down.' }],
    });
    renderPanel();

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['admin.error.storage_unavailable']);
  });

  it('asks for confirmation before deleting a user', async () => {
    const sent = stubBackend();
    renderPanel();
    await screen.findByText('ada lovelace');

    fireEvent.click(firstDeleteButton());
    const dialog = screen.getByRole('alertdialog');
    expect(dialog.textContent).toContain('Delete ada lovelace and all their enrollment data?');
    expect(writes(sent)).toEqual([]);

    fireEvent.click(within(dialog).getByRole('button', { name: enMessages['admin.users.cancel'] }));
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(writes(sent)).toEqual([]);

    fireEvent.click(firstDeleteButton());
    fireEvent.click(
      within(screen.getByRole('alertdialog')).getByRole('button', {
        name: enMessages['admin.users.confirm'],
      }),
    );

    expect(await screen.findByText(enMessages['admin.users.deleted'])).toBeDefined();
    expect(writes(sent)).toEqual([{ method: 'DELETE', path: '/admin/users/id-ada', body: null }]);
    expect(screen.queryByText('ada lovelace')).toBeNull();
    expect(screen.getByText('mario rossi')).toBeDefined();
  });

  it('keeps a user whose deletion fails with an empty error response', async () => {
    stubBackend({ 'DELETE /admin/users/id-ada': emptyServerError });
    renderPanel();
    await screen.findByText('ada lovelace');

    fireEvent.click(firstDeleteButton());
    fireEvent.click(
      within(screen.getByRole('alertdialog')).getByRole('button', {
        name: enMessages['admin.users.confirm'],
      }),
    );

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['admin.error.internal_error']);
    expect(screen.queryByText(enMessages['admin.users.deleted'])).toBeNull();
    expect(screen.getByText('ada lovelace')).toBeDefined();
  });

  it('offers only the engines returned by the API and switches to the chosen one', async () => {
    const sent = stubBackend();
    renderPanel();

    const select = await screen.findByLabelText(enMessages['admin.engine.label']);
    const options = within(select).getAllByRole('option');
    expect(options.map((option) => option.getAttribute('value'))).toEqual([
      'faster_whisper',
      'mlx_whisper',
    ]);
    expect((select as HTMLSelectElement).value).toBe('faster_whisper');

    fireEvent.change(select, { target: { value: 'mlx_whisper' } });
    fireEvent.click(screen.getByRole('button', { name: enMessages['admin.engine.save'] }));

    expect(await screen.findByText(enMessages['admin.saved'])).toBeDefined();
    expect(writes(sent)).toEqual([
      { method: 'PUT', path: '/admin/asr-engine', body: { engine: 'mlx_whisper' } },
    ]);
  });

  it('shows why an engine cannot be used', async () => {
    stubBackend({
      'PUT /admin/asr-engine': [409, { code: 'engine_unavailable', message: 'No.' }],
    });
    renderPanel();

    const select = await screen.findByLabelText(enMessages['admin.engine.label']);
    fireEvent.change(select, { target: { value: 'mlx_whisper' } });
    fireEvent.click(screen.getByRole('button', { name: enMessages['admin.engine.save'] }));

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['admin.error.engine_unavailable']);
  });

  it('reports an engine switch failing with an empty error response', async () => {
    stubBackend({ 'PUT /admin/asr-engine': emptyServerError });
    renderPanel();

    const select = await screen.findByLabelText(enMessages['admin.engine.label']);
    fireEvent.change(select, { target: { value: 'mlx_whisper' } });
    fireEvent.click(screen.getByRole('button', { name: enMessages['admin.engine.save'] }));

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['admin.error.internal_error']);
    expect(screen.queryByText(enMessages['admin.saved'])).toBeNull();
  });

  it('turns demo mode on', async () => {
    const sent = stubBackend();
    renderPanel();

    const on = await screen.findByLabelText(enMessages['admin.demo.on']);
    expect((on as HTMLInputElement).checked).toBe(false);
    fireEvent.click(on);

    await waitFor(() => expect((on as HTMLInputElement).checked).toBe(true));
    expect(writes(sent)).toEqual([
      { method: 'PUT', path: '/admin/demo-mode', body: { enabled: true } },
    ]);
  });

  it('keeps demo mode off when the change fails with an empty error response', async () => {
    stubBackend({ 'PUT /admin/demo-mode': emptyServerError });
    renderPanel();

    const on = await screen.findByLabelText(enMessages['admin.demo.on']);
    fireEvent.click(on);

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['admin.error.internal_error']);
    expect(screen.queryByText(enMessages['admin.saved'])).toBeNull();
    expect((on as HTMLInputElement).checked).toBe(false);
  });

  it('marks threshold changes as temporary', async () => {
    stubBackend();
    renderPanel();

    expect(await screen.findByText(enMessages['admin.thresholds.temporary'])).toBeDefined();
  });

  it('does not send invalid thresholds', async () => {
    const sent = stubBackend();
    renderPanel();

    const tLow = await screen.findByLabelText(enMessages['admin.thresholds.tLow']);
    fireEvent.change(tLow, { target: { value: '0.9' } });
    fireEvent.click(screen.getByRole('button', { name: enMessages['admin.thresholds.save'] }));
    expect(screen.getByRole('alert').textContent).toBe(enMessages['admin.thresholds.lowAboveHigh']);

    fireEvent.change(tLow, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: enMessages['admin.thresholds.save'] }));
    expect(screen.getByRole('alert').textContent).toBe(enMessages['admin.thresholds.required']);

    expect(writes(sent)).toEqual([]);
  });

  it('sends valid thresholds as numbers and shows the applied values', async () => {
    const sent = stubBackend();
    renderPanel();

    const tLow = await screen.findByLabelText(enMessages['admin.thresholds.tLow']);
    const tHigh = screen.getByLabelText(enMessages['admin.thresholds.tHigh']);
    const tFinal = screen.getByLabelText(enMessages['admin.thresholds.tFinal']);
    const tVoice = screen.getByLabelText(enMessages['admin.thresholds.tVoice']);
    expect((tHigh as HTMLInputElement).value).toBe('0.7');
    expect((tVoice as HTMLInputElement).value).toBe('0.5');
    fireEvent.change(tLow, { target: { value: '0.3' } });
    fireEvent.change(tHigh, { target: { value: '0.8' } });
    fireEvent.change(tFinal, { target: { value: '0.6' } });
    fireEvent.change(tVoice, { target: { value: '0.4' } });
    fireEvent.click(screen.getByRole('button', { name: enMessages['admin.thresholds.save'] }));

    expect(await screen.findByText(enMessages['admin.saved'])).toBeDefined();
    expect(writes(sent)).toEqual([
      {
        method: 'PUT',
        path: '/admin/thresholds',
        body: { t_low: 0.3, t_high: 0.8, t_final: 0.6, t_voice: 0.4 },
      },
    ]);
  });

  it('reports thresholds failing with an empty error response', async () => {
    stubBackend({ 'PUT /admin/thresholds': emptyServerError });
    renderPanel();

    await screen.findByLabelText(enMessages['admin.thresholds.tLow']);
    fireEvent.click(screen.getByRole('button', { name: enMessages['admin.thresholds.save'] }));

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['admin.error.internal_error']);
    expect(screen.queryByText(enMessages['admin.saved'])).toBeNull();
  });
});
