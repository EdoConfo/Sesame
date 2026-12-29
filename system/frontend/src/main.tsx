import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App.tsx';
import { I18nProvider } from './i18n/I18nProvider.tsx';
import { LanguageSelector } from './i18n/LanguageSelector.tsx';
import './styles.css';

const container = document.getElementById('root');
if (container === null) {
  throw new Error('The #root element is missing from index.html.');
}

createRoot(container).render(
  <StrictMode>
    <I18nProvider>
      <header>
        <LanguageSelector />
      </header>
      <App />
    </I18nProvider>
  </StrictMode>,
);
