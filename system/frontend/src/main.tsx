import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App.tsx';
import { Customization } from './customization/Customization.tsx';
import { restoreCustomization } from './customization/storage.ts';
import { I18nProvider } from './i18n/I18nProvider.tsx';
import './styles.css';

const container = document.getElementById('root');
if (container === null) {
  throw new Error('The #root element is missing from index.html.');
}

restoreCustomization();
createRoot(container).render(
  <StrictMode>
    <I18nProvider>
      <App tools={<Customization />} />
    </I18nProvider>
  </StrictMode>,
);
