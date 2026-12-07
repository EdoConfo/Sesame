/**
 * Provides the current language and its strings to the whole application.
 */
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { I18nContext, type I18nValue } from './context.ts';
import { dictionaries } from './dictionaries.ts';
import type { MessageKey } from './en.ts';
import type { Language } from './languages.ts';
import { loadLanguage, saveLanguage } from './storage.ts';

/** Props of {@link I18nProvider}. */
export interface I18nProviderProps {
  readonly children: ReactNode;
}

/**
 * Starts from the language remembered in the browser (English if none) and lets children switch it.
 *
 * @param props - The components that need translated strings.
 */
export function I18nProvider({ children }: I18nProviderProps) {
  const [language, setLanguageState] = useState<Language>(loadLanguage);

  // Keep the document language in step, so screen readers and hyphenation follow the choice.
  useEffect(() => {
    document.documentElement.lang = language;
  }, [language]);

  const setLanguage = useCallback((next: Language) => {
    saveLanguage(next);
    setLanguageState(next);
  }, []);

  const value = useMemo<I18nValue>(() => {
    const messages = dictionaries[language];
    return { language, setLanguage, t: (key: MessageKey) => messages[key] };
  }, [language, setLanguage]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}
