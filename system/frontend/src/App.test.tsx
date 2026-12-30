import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import manifestSource from '../public/manifest.webmanifest?raw';
import { App } from './App.tsx';
import { createApiClient } from './api/client.ts';
import { fakeBrowser, restoreBrowser } from './components/Door/fakeBrowser.ts';
import { enMessages, type MessageKey } from './i18n/en.ts';
import { I18nProvider } from './i18n/I18nProvider.tsx';
import { itMessages } from './i18n/it.ts';
import { languageStorageKey } from './i18n/storage.ts';
import { preferenceKeys } from './features/preferences/preferences.ts';

// Node.js refuses relative addresses outside a page, so the tests give the client a full one.
const backendUrl = 'http://127.0.0.1:8000/api';

/** Time the opening animation takes, with some room, in milliseconds. */
const openingMs = 6000;

/** Lets some time pass, with the requests and the animations that end in it. */
async function pass(milliseconds: number) {
  await act(() => vi.advanceTimersByTimeAsync(milliseconds));
}

/**
 * Shows the app on a fake backend, with the door already shut.
 *
 * @param replies - Body answered for each path; every other request finds the backend down, which
 *   is enough to show a screen.
 */
async function renderApp(replies: Readonly<Record<string, unknown>> = {}) {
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
  await pass(openingMs);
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

/** Tells whether the home cannot be reached, because the preferences cover it. */
function isHomeCovered(): boolean {
  return screen.getByText(enMessages['app.title']).closest('[inert]') !== null;
}

beforeEach(() => {
  fakeBrowser();
});

afterEach(() => {
  cleanup();
  restoreBrowser();
  localStorage.clear();
  delete document.documentElement.dataset.theme;
});

describe('App', () => {
  it('starts on the home inside the main landmark, with no other screen for a user', async () => {
    await renderApp();

    const main = screen.getByRole('main');
    expect(within(main).getByRole('heading', { level: 1 }).textContent).toBe(
      enMessages['app.title'],
    );
    expect(within(main).getByRole('button', { name: enMessages['door.label'] })).toBeDefined();
    expect(screen.queryByRole('radio')).toBeNull();
  });

  it('asks to turn the phone in the language of the interface', async () => {
    // Only the style sheet knows when to show it, and jsdom applies none.
    await renderApp();
    expect(screen.getByText(enMessages['app.upright'])).toBeDefined();

    cleanup();
    localStorage.setItem(languageStorageKey, 'it');
    await renderApp();
    expect(screen.getByText(itMessages['app.upright'])).toBeDefined();
  });

  it('offers the enrollment only in the interface of the admin', async () => {
    localStorage.setItem(preferenceKeys.role, 'admin');
    await renderApp();
    fireEvent.click(screen.getByRole('radio', { name: enMessages['home.enrollment'] }));
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Ada Lovelace' } });

    // Back to a user in the middle of an enrollment, nothing of it is left.
    openPreferences();
    choose('preferences.role', 'preferences.user');
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('radio', { name: enMessages['home.enrollment'] })).toBeNull();
    expect(screen.getByText(enMessages['home.alone'])).toBeDefined();

    choose('preferences.role', 'preferences.admin');
    const enrollment = screen.getByRole<HTMLInputElement>('radio', {
      name: enMessages['home.enrollment'],
      hidden: true,
    });
    expect(enrollment.checked).toBe(false);
    fireEvent.click(enrollment);
    expect(screen.getByRole<HTMLInputElement>('textbox').value).toBe('');
  });

  it('shows the admin panel only in the interface of the admin', async () => {
    await renderApp();
    const drawer = openPreferences();
    expect(within(drawer).getByText(enMessages['preferences.academic'])).toBeDefined();
    expect(within(drawer).queryByText(enMessages['admin.title'])).toBeNull();

    choose('preferences.role', 'preferences.admin');
    expect(within(drawer).getByRole('heading', { name: enMessages['admin.title'] })).toBeDefined();

    choose('preferences.role', 'preferences.user');
    expect(within(drawer).queryByText(enMessages['admin.title'])).toBeNull();
  });

  it('keeps every choice after a reload', async () => {
    await renderApp();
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
    await renderApp();
    expect(document.documentElement.dataset.theme).toBe('dark');
    fireEvent.click(screen.getByRole('button', { name: itMessages['preferences.title'] }));
    expect(chosen()).toEqual(['Italiano', 'Scuro', 'Disattiva', 'Admin']);
  });

  it('falls back to the defaults when the stored values are wrong', async () => {
    for (const key of [languageStorageKey, ...Object.values(preferenceKeys)]) {
      localStorage.setItem(key, 'wrong');
    }
    await renderApp();
    openPreferences();

    expect(chosen()).toEqual(['English', 'Light', 'On', 'User']);
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('moves the focus into the preferences and back to their button after Escape', async () => {
    await renderApp();
    const button = screen.getByRole('button', { name: enMessages['preferences.title'] });
    button.focus();
    const drawer = openPreferences();
    expect(document.activeElement).toBe(
      within(drawer).getByRole('button', { name: enMessages['preferences.close'] }),
    );
    // Nothing under the drawer can be reached meanwhile.
    expect(isHomeCovered()).toBe(true);

    fireEvent.keyDown(document.body, { key: 'Escape' });
    // Still there while it slides away.
    expect(screen.getByRole('dialog')).toBe(drawer);
    endAnimation(drawer);

    expect(screen.queryByRole('dialog')).toBeNull();
    expect(isHomeCovered()).toBe(false);
    expect(document.activeElement).toBe(button);
  });

  it('leaves the space bar to the door after the preferences were opened with a click', async () => {
    await renderApp();
    const button = screen.getByRole('button', { name: enMessages['preferences.title'] });
    button.focus();
    // A click with the mouse counts how many there were, one made with the keyboard does not.
    fireEvent.click(button, { detail: 1 });
    const drawer = screen.getByRole('dialog');
    fireEvent.keyDown(document.body, { key: 'Escape' });
    endAnimation(drawer);

    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(document.body);
  });

  it('closes the preferences with their button and with a click beside them', async () => {
    await renderApp();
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
    await renderApp({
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
    await pass(0);
    const users = screen.getByRole('button', {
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

describe('web manifest', () => {
  it('opens the app on its own, upright', () => {
    expect(JSON.parse(manifestSource)).toMatchObject({
      name: enMessages['app.title'],
      display: 'standalone',
      orientation: 'portrait',
    });
  });
});
