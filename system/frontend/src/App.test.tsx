import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from './App.tsx';
import { createApiClient } from './api/client.ts';
import { enMessages, type MessageKey } from './i18n/en.ts';
import { I18nProvider } from './i18n/I18nProvider.tsx';
import { itMessages } from './i18n/it.ts';
import { languageStorageKey } from './i18n/storage.ts';
import { preferenceKeys } from './features/preferences/preferences.ts';

// Node.js refuses relative addresses outside a page, so the tests give the client a full one.
const backendUrl = 'http://127.0.0.1:8000/api';

/** Navigation key and heading key of every screen. */
const screens: readonly (readonly [MessageKey, MessageKey])[] = [
  ['nav.enrollment', 'enrollment.title'],
  ['nav.verification', 'verification.title'],
];

/**
 * Shows the app on a fake backend.
 *
 * @param replies - Body answered for each path; every other request finds the backend down, which
 *   is enough to show a screen.
 */
function renderApp(replies: Readonly<Record<string, unknown>> = {}) {
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(async (input) => {
      const body = replies[new URL((input as Request).url).pathname];
      return body === undefined ? Response.json({}, { status: 503 }) : Response.json(body);
    }),
  );
  render(
    <I18nProvider>
      <App client={createApiClient(backendUrl)} />
    </I18nProvider>,
  );
}

/** Opens the preferences with their button and returns the drawer. */
function openPreferences(): HTMLElement {
  fireEvent.click(screen.getByRole('button', { name: enMessages['preferences.title'] }));
  return screen.getByRole('dialog', { name: enMessages['preferences.title'] });
}

/** Ends the animation of an element, which never runs in jsdom. */
function endAnimation(element: HTMLElement) {
  fireEvent.animationEnd(element);
  // React listens to the prefixed name when the browser has no `AnimationEvent`, like jsdom.
  fireEvent(element, new Event('webkitAnimationEnd', { bubbles: true }));
}

/** Chooses an option of the drawer by its text. */
function choose(group: MessageKey, option: MessageKey) {
  const choice = screen.getByRole('radiogroup', { name: enMessages[group] });
  fireEvent.click(within(choice).getByRole('radio', { name: enMessages[option] }));
}

/** Text of the option chosen in every group of the drawer, from top to bottom. */
function chosen(): (string | null | undefined)[] {
  return within(screen.getByRole('dialog'))
    .getAllByRole<HTMLInputElement>('radio')
    .filter((radio) => radio.checked)
    .map((radio) => radio.parentElement?.textContent);
}

function navigation(): HTMLElement {
  return screen.getByRole('navigation', { name: enMessages['nav.label'] });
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
  localStorage.clear();
  delete document.documentElement.dataset.theme;
});

describe('App', () => {
  it('starts on the enrollment screen inside the main landmark', () => {
    renderApp();

    const main = screen.getByRole('main');
    expect(within(main).getByRole('heading', { level: 1 }).textContent).toBe(
      enMessages['enrollment.title'],
    );
    const current = within(navigation()).getByRole('button', { current: 'page' });
    expect(current.textContent).toBe(enMessages['nav.enrollment']);
  });

  it.each(screens)('reaches the screen of %s', (navKey, titleKey) => {
    renderApp();

    fireEvent.click(within(navigation()).getByRole('button', { name: enMessages[navKey] }));

    const main = screen.getByRole('main');
    expect(within(main).getByRole('heading', { level: 1 }).textContent).toBe(enMessages[titleKey]);
    const current = within(navigation()).getByRole('button', { current: 'page' });
    expect(current.textContent).toBe(enMessages[navKey]);
  });

  it('shows the navigation labels in Italian when Italian is chosen', () => {
    localStorage.setItem(languageStorageKey, 'it');
    renderApp();

    const nav = screen.getByRole('navigation', { name: itMessages['nav.label'] });
    const labels = within(within(nav).getByRole('list'))
      .getAllByRole('button')
      .map((button) => button.textContent);
    expect(labels).toEqual(screens.map(([navKey]) => itMessages[navKey]));
    expect(
      within(nav).getByRole('button', { name: itMessages['preferences.title'] }),
    ).toBeDefined();
  });

  it('shows the admin panel only in the interface of the admin', () => {
    renderApp();
    const drawer = openPreferences();
    expect(within(drawer).getByText(enMessages['preferences.academic'])).toBeDefined();
    expect(within(drawer).queryByText(enMessages['admin.title'])).toBeNull();

    choose('preferences.role', 'preferences.admin');
    expect(within(drawer).getByRole('heading', { name: enMessages['admin.title'] })).toBeDefined();

    choose('preferences.role', 'preferences.user');
    expect(within(drawer).queryByText(enMessages['admin.title'])).toBeNull();
  });

  it('keeps every choice after a reload', () => {
    renderApp();
    openPreferences();
    expect(chosen()).toEqual(['English', 'Light', 'On', 'User']);
    expect(document.documentElement.dataset.theme).toBe('light');

    choose('preferences.theme', 'preferences.dark');
    choose('preferences.opening', 'preferences.off');
    choose('preferences.role', 'preferences.admin');
    choose('language.label', 'language.it');
    expect(document.documentElement.dataset.theme).toBe('dark');

    // A new page knows only what the browser kept.
    cleanup();
    delete document.documentElement.dataset.theme;
    renderApp();
    expect(document.documentElement.dataset.theme).toBe('dark');
    fireEvent.click(screen.getByRole('button', { name: itMessages['preferences.title'] }));
    expect(chosen()).toEqual(['Italiano', 'Scuro', 'Disattiva', 'Admin']);
  });

  it('falls back to the defaults when the stored values are wrong', () => {
    for (const key of [languageStorageKey, ...Object.values(preferenceKeys)]) {
      localStorage.setItem(key, 'wrong');
    }
    renderApp();
    openPreferences();

    expect(chosen()).toEqual(['English', 'Light', 'On', 'User']);
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('moves the focus into the preferences and back to their button after Escape', () => {
    renderApp();
    const button = screen.getByRole('button', { name: enMessages['preferences.title'] });
    const drawer = openPreferences();
    expect(document.activeElement).toBe(
      within(drawer).getByRole('button', { name: enMessages['preferences.close'] }),
    );
    // Nothing under the drawer can be reached meanwhile.
    expect(navigation().hasAttribute('inert')).toBe(true);

    fireEvent.keyDown(document.body, { key: 'Escape' });
    // Still there while it slides away.
    expect(screen.getByRole('dialog')).toBe(drawer);
    endAnimation(drawer);

    expect(screen.queryByRole('dialog')).toBeNull();
    expect(navigation().hasAttribute('inert')).toBe(false);
    expect(document.activeElement).toBe(button);
  });

  it('closes the preferences with their button and with a click beside them', () => {
    renderApp();
    let drawer = openPreferences();
    fireEvent.click(within(drawer).getByRole('button', { name: enMessages['preferences.close'] }));
    endAnimation(drawer);
    expect(screen.queryByRole('dialog')).toBeNull();

    drawer = openPreferences();
    fireEvent.click(drawer);
    endAnimation(drawer);
    expect(screen.getByRole('dialog')).toBe(drawer);
    fireEvent.click(drawer.parentElement as HTMLElement);
    endAnimation(drawer);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('closes the users before the preferences with Escape', async () => {
    localStorage.setItem(preferenceKeys.role, 'admin');
    renderApp({
      '/api/admin/settings': {
        asr_engine: 'faster_whisper',
        available_engines: ['faster_whisper'],
        demo_mode: false,
        profile: 'fake',
        thresholds: { t_low: 0.35, t_high: 0.7, t_final: 0.55, t_voice: 0.5 },
      },
      '/api/admin/users': { users: [] },
    });
    const drawer = openPreferences();
    const users = await screen.findByRole('button', {
      name: new RegExp(enMessages['admin.users.title']),
    });
    fireEvent.click(users);

    fireEvent.keyDown(document.body, { key: 'Escape' });
    endAnimation(drawer);
    expect(users.getAttribute('aria-expanded')).toBe('false');
    expect(document.activeElement).toBe(users);

    fireEvent.keyDown(document.body, { key: 'Escape' });
    endAnimation(drawer);
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
