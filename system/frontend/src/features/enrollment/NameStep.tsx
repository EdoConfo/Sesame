/**
 * First step: the language of the answers and the claimed name.
 */
import { useId, useState, type ChangeEvent, type FormEvent } from 'react';
import { useTranslation } from '../../i18n/context.ts';
import { isLanguage, languages, type Language } from '../../i18n/languages.ts';

/** Props of {@link NameStep}. */
export interface NameStepProps {
  /** True while the enrollment is being started; the form is disabled meanwhile. */
  readonly busy: boolean;
  /**
   * Starts the enrollment.
   *
   * @param name - Name and surname as typed, without surrounding spaces; never empty.
   * @param language - Language of the questions and of the spoken answers.
   */
  readonly onStart: (name: string, language: Language) => void;
  /** Called instead of `onStart` when the name is empty, so the parent can show the error. */
  readonly onInvalidName: () => void;
}

/**
 * Form with the answer language and the name and surname.
 *
 * The answer language starts from the interface language but is chosen separately: answers are
 * checked as text, so it is the language the person must use at every access.
 *
 * @param props - Busy flag and what to do on submit.
 */
export function NameStep({ busy, onStart, onInvalidName }: NameStepProps) {
  const { language: interfaceLanguage, t } = useTranslation();
  const languageId = useId();
  const nameId = useId();
  const [language, setLanguage] = useState<Language>(interfaceLanguage);
  const [name, setName] = useState('');

  const onLanguageChange = (event: ChangeEvent<HTMLSelectElement>) => {
    const value = event.target.value;
    if (isLanguage(value)) {
      setLanguage(value);
    }
  };

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = name.trim();
    if (trimmed === '') {
      onInvalidName();
      return;
    }
    onStart(trimmed, language);
  };

  return (
    <form onSubmit={onSubmit}>
      <fieldset disabled={busy}>
        <p>{t('enrollment.name.instructions')}</p>
        <label htmlFor={languageId}>{t('language.label')}</label>
        <select id={languageId} value={language} onChange={onLanguageChange}>
          {languages.map((code) => (
            <option key={code} value={code}>
              {t(`language.${code}`)}
            </option>
          ))}
        </select>
        <label htmlFor={nameId}>{t('enrollment.name.label')}</label>
        <input
          id={nameId}
          type="text"
          autoComplete="name"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <button type="submit">{t('enrollment.name.start')}</button>
      </fieldset>
    </form>
  );
}
