import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from './App.tsx';
import { createApiClient } from './api/client.ts';
import { enMessages, type MessageKey } from './i18n/en.ts';
import { I18nProvider } from './i18n/I18nProvider.tsx';
import { itMessages } from './i18n/it.ts';
import { languageStorageKey } from './i18n/storage.ts';

// Node.js refuses relative addresses outside a page, so the tests give the client a full one.
const backendUrl = 'http://127.0.0.1:8000/api';

/** Navigation key and heading key of every screen. */
const screens: readonly (readonly [MessageKey, MessageKey])[] = [
  ['nav.enrollment', 'enrollment.title'],
  ['nav.verification', 'verification.title'],
  ['nav.admin', 'admin.title'],
];

function renderApp() {
  // The admin panel loads data when shown; an unreachable backend is enough to render it.
  vi.stubGlobal(
    'fetch',
    vi.fn<typeof fetch>(async () => Response.json({}, { status: 503 })),
  );
  render(
    <I18nProvider>
      <App client={createApiClient(backendUrl)} />
    </I18nProvider>,
  );
}

function navigation(): HTMLElement {
  return screen.getByRole('navigation', { name: enMessages['nav.label'] });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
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
    const labels = within(nav)
      .getAllByRole('button')
      .map((button) => button.textContent);
    expect(labels).toEqual(screens.map(([navKey]) => itMessages[navKey]));
  });
});
