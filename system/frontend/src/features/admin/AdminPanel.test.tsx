import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from '../../api/client.ts';
import { enMessages } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { PreferencesDrawer } from '../preferences/index.ts';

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
  { id: 'id-nicolo', language: 'it', name: "nicolò d'angelo" },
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

/** Shows the panel where the person finds it: in the preferences of an admin. */
function renderPanel() {
  render(
    <I18nProvider>
      <PreferencesDrawer
        client={createApiClient(backendUrl)}
        role="admin"
        onRole={() => undefined}
        onClosed={() => undefined}
      />
    </I18nProvider>,
  );
}

/** Button that opens the drawer of the users, on screen once the panel is loaded. */
async function usersButton(): Promise<HTMLElement> {
  return screen.findByRole('button', { name: new RegExp(enMessages['admin.users.title']) });
}

/** Loads the panel, opens the drawer of the users and returns it. */
async function openUsers(): Promise<HTMLElement> {
  renderPanel();
  fireEvent.click(await usersButton());
  return screen.getByRole('complementary', { name: enMessages['admin.users.title'] });
}

/** Row of the table holding a text. */
function rowOf(text: string): HTMLElement {
  const row = screen.getByText(text).closest('tr');
  if (row === null) {
    throw new Error(`"${text}" is not in the table.`);
  }
  return row;
}

/** Presses the delete button of a user and returns the row with the question. */
function askToDelete(name: string): HTMLElement {
  fireEvent.click(
    within(rowOf(name)).getByRole('button', { name: enMessages['admin.users.delete'] }),
  );
  return rowOf(`Delete ${name} and all their enrollment data?`);
}

function pressIn(row: HTMLElement, key: 'admin.users.cancel' | 'admin.users.confirm') {
  fireEvent.click(within(row).getByRole('button', { name: enMessages[key] }));
}

/** Names in the table, in the order shown. */
function namesIn(drawer: HTMLElement): (string | null | undefined)[] {
  return within(drawer)
    .getAllByRole('row')
    .slice(1)
    .map((row) => row.querySelector('td')?.textContent);
}

/** Choice that turns demo mode on, once the panel is loaded. */
async function demoOn(): Promise<HTMLElement> {
  const group = await screen.findByRole('group', { name: enMessages['admin.demo.title'] });
  return within(group).getByRole('radio', { name: enMessages['admin.demo.on'] });
}

function writes(sent: readonly SentRequest[]): SentRequest[] {
  return sent.filter((request) => request.method !== 'GET');
}

beforeEach(() => {
  // Not in jsdom, which has no layout to observe.
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe(): void {}
      disconnect(): void {}
    },
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('AdminPanel', () => {
  it('lists the users once loaded', async () => {
    stubBackend();
    renderPanel();

    expect(screen.getByText(enMessages['admin.loading'])).toBeDefined();
    const button = await usersButton();
    expect(button.textContent).toContain('3');
    fireEvent.click(button);
    expect(screen.getByText('Ada Lovelace')).toBeDefined();
    expect(within(rowOf('Mario Rossi')).getByText(enMessages['language.it'])).toBeDefined();
    expect(screen.getByText("Nicolò D'Angelo")).toBeDefined();
    expect(screen.getByText('3 in total')).toBeDefined();
  });

  it('says so when nobody is enrolled', async () => {
    stubBackend({ 'GET /admin/users': [200, { users: [] }] });
    const drawer = await openUsers();

    expect(within(drawer).getByText(enMessages['admin.users.empty'])).toBeDefined();
  });

  it('shows the translated error when loading fails', async () => {
    stubBackend({
      'GET /admin/users': [503, { code: 'storage_unavailable', message: 'Down.' }],
    });
    renderPanel();

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['admin.error.storage_unavailable']);
  });

  it('opens the users with the focus on the search and gives it back when they close', async () => {
    stubBackend();
    renderPanel();
    const button = await usersButton();
    const slot = screen.getByLabelText(enMessages['admin.users.search']).closest('.users-slot');
    expect(slot?.hasAttribute('inert')).toBe(true);

    fireEvent.click(button);
    expect(button.getAttribute('aria-expanded')).toBe('true');
    expect(slot?.hasAttribute('inert')).toBe(false);
    expect(document.activeElement).toBe(screen.getByLabelText(enMessages['admin.users.search']));

    fireEvent.click(screen.getByRole('button', { name: enMessages['admin.users.close'] }));
    expect(button.getAttribute('aria-expanded')).toBe('false');
    expect(slot?.hasAttribute('inert')).toBe(true);
    expect(document.activeElement).toBe(button);
  });

  it('finds users by name, whatever the case and the accents', async () => {
    stubBackend();
    const drawer = await openUsers();
    const search = screen.getByLabelText(enMessages['admin.users.search']);

    fireEvent.change(search, { target: { value: ' NICOLO ' } });
    expect(namesIn(drawer)).toEqual(["Nicolò D'Angelo"]);
    expect(screen.getByText('1 of 3')).toBeDefined();

    fireEvent.change(search, { target: { value: 'màrio' } });
    expect(namesIn(drawer)).toEqual(['Mario Rossi']);

    fireEvent.change(search, { target: { value: 'zoe' } });
    expect(within(drawer).getByText(enMessages['admin.users.noMatch'])).toBeDefined();

    fireEvent.change(search, { target: { value: '' } });
    expect(namesIn(drawer)).toHaveLength(3);
  });

  it('asks for confirmation before deleting a user', async () => {
    const sent = stubBackend();
    const drawer = await openUsers();

    const question = askToDelete('Ada Lovelace');
    expect(document.activeElement?.textContent).toBe(enMessages['admin.users.cancel']);
    expect(writes(sent)).toEqual([]);

    pressIn(question, 'admin.users.cancel');
    expect(namesIn(drawer)).toEqual(['Ada Lovelace', 'Mario Rossi', "Nicolò D'Angelo"]);
    expect(rowOf('Ada Lovelace').contains(document.activeElement)).toBe(true);
    expect(writes(sent)).toEqual([]);

    pressIn(askToDelete('Ada Lovelace'), 'admin.users.confirm');

    expect(await screen.findByText(enMessages['admin.users.deleted'])).toBeDefined();
    expect(writes(sent)).toEqual([{ method: 'DELETE', path: '/admin/users/id-ada', body: null }]);
    expect(namesIn(drawer)).toEqual(['Mario Rossi', "Nicolò D'Angelo"]);
    expect((await usersButton()).textContent).toContain('2');
    expect(document.activeElement).toBe(screen.getByLabelText(enMessages['admin.users.search']));
  });

  it('forgets the question when the search changes', async () => {
    const sent = stubBackend();
    await openUsers();

    askToDelete('Ada Lovelace');
    const search = screen.getByLabelText(enMessages['admin.users.search']);
    fireEvent.change(search, { target: { value: 'ada' } });

    expect(screen.queryByRole('button', { name: enMessages['admin.users.cancel'] })).toBeNull();
    expect(writes(sent)).toEqual([]);
  });

  it('removes from the list a user who was already gone', async () => {
    stubBackend({
      'DELETE /admin/users/id-ada': [404, { code: 'profile_not_found', message: 'No.' }],
    });
    const drawer = await openUsers();

    pressIn(askToDelete('Ada Lovelace'), 'admin.users.confirm');

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['admin.error.profile_not_found']);
    expect(namesIn(drawer)).toEqual(['Mario Rossi', "Nicolò D'Angelo"]);
  });

  it('keeps a user whose deletion fails with an empty error response', async () => {
    stubBackend({ 'DELETE /admin/users/id-ada': emptyServerError });
    await openUsers();

    pressIn(askToDelete('Ada Lovelace'), 'admin.users.confirm');

    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(enMessages['admin.error.internal_error']);
    expect(screen.queryByText(enMessages['admin.users.deleted'])).toBeNull();
    expect(screen.getByText('Ada Lovelace')).toBeDefined();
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

    const on = await demoOn();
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

    const on = await demoOn();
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
