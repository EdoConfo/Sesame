/**
 * Lets the person choose the interface language.
 */
import { useId, type ChangeEvent } from 'react';
import { useTranslation } from './context.ts';
import { isLanguage, languages } from './languages.ts';

/** Drop-down list of the supported languages, labelled in the current language. */
export function LanguageSelector() {
  const { language, setLanguage, t } = useTranslation();
  const selectId = useId();

  const onChange = (event: ChangeEvent<HTMLSelectElement>) => {
    const value = event.target.value;
    if (isLanguage(value)) {
      setLanguage(value);
    }
  };

  return (
    <div>
      <label htmlFor={selectId}>{t('language.label')}</label>
      <select id={selectId} value={language} onChange={onChange}>
        {languages.map((code) => (
          <option key={code} value={code}>
            {t(`language.${code}`)}
          </option>
        ))}
      </select>
    </div>
  );
}
