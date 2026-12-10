import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { useTranslation } from './context.ts';
import { dictionaries } from './dictionaries.ts';
import { enMessages } from './en.ts';
import { I18nProvider } from './I18nProvider.tsx';
import { LanguageSelector } from './LanguageSelector.tsx';
import { languages } from './languages.ts';
import { languageStorageKey } from './storage.ts';

function Title() {
  const { t } = useTranslation();
  return <h1>{t('app.title')}</h1>;
}

function renderWithProvider() {
  return render(
    <I18nProvider>
      <LanguageSelector />
      <Title />
    </I18nProvider>,
  );
}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(cleanup);

describe('I18nProvider', () => {
  it('shows English when no language was chosen', () => {
    renderWithProvider();
    expect(screen.getByLabelText(enMessages['language.label'])).toBeDefined();
    expect(document.documentElement.lang).toBe('en');
  });

  it('switches to Italian and remembers the choice', () => {
    renderWithProvider();
    fireEvent.change(screen.getByLabelText('Language'), { target: { value: 'it' } });

    expect(screen.getByLabelText('Lingua')).toBeDefined();
    expect(window.localStorage.getItem(languageStorageKey)).toBe('it');
    expect(document.documentElement.lang).toBe('it');
  });

  it('starts from the language remembered on a previous visit', () => {
    window.localStorage.setItem(languageStorageKey, 'it');
    renderWithProvider();
    expect(screen.getByLabelText('Lingua')).toBeDefined();
  });

  it('ignores an unsupported stored language', () => {
    window.localStorage.setItem(languageStorageKey, 'xx');
    renderWithProvider();
    expect(screen.getByLabelText('Language')).toBeDefined();
  });

  it('refuses to translate outside a provider', () => {
    // React logs the thrown error; the assertion is only that rendering fails.
    expect(() => render(<Title />)).toThrow('I18nProvider');
  });
});

describe('dictionaries', () => {
  it('give a non-empty string for every key in every language', () => {
    for (const language of languages) {
      const messages = dictionaries[language];
      expect(Object.keys(messages).sort()).toEqual(Object.keys(enMessages).sort());
      for (const text of Object.values(messages)) {
        expect(text.trim()).not.toBe('');
      }
    }
  });

  it('use the same placeholders as English in every language', () => {
    // A translated placeholder, e.g. {corrente} for {current}, would show up unfilled on screen.
    const placeholders = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();
    for (const language of languages) {
      const messages = dictionaries[language];
      for (const [key, text] of Object.entries(enMessages)) {
        expect(placeholders(messages[key as keyof typeof enMessages]), key).toEqual(
          placeholders(text),
        );
      }
    }
  });
});

describe('admin error messages', () => {
  // Codes the admin endpoints can return, as in `ErrorCode` of the backend.
  const adminErrorCodes = [
    'decryption_failed',
    'storage_unavailable',
    'profile_not_found',
    'invalid_input',
    'engine_unavailable',
    'invalid_thresholds',
    'internal_error',
  ];

  it('exist for every admin error code and for unknown errors', () => {
    const keys = Object.keys(enMessages);
    for (const code of [...adminErrorCodes, 'generic']) {
      expect(keys).toContain(`admin.error.${code}`);
    }
  });

  it('name the user in the delete confirmation in every language', () => {
    for (const language of languages) {
      expect(dictionaries[language]['admin.users.confirmDelete']).toContain('{name}');
    }
  });
});
