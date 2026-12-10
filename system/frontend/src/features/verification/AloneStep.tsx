/**
 * Screen shown before a session starts: the request to be alone and the language to speak in.
 */
import { useId, useState, type ChangeEvent, type FormEvent } from 'react';
import { useTranslation } from '../../i18n/context.ts';
import { isLanguage, languages, type Language } from '../../i18n/languages.ts';

/** Props of {@link AloneStep}. */
export interface AloneStepProps {
  /** True while the session is being started; the form is disabled meanwhile. */
  readonly busy: boolean;
  /**
   * Starts the session once the person confirms they are alone.
   *
   * @param language - Language of the questions and of the spoken clips.
   */
  readonly onStart: (language: Language) => void;
}

/**
 * Asks the person to be alone for the whole session before anything is recorded.
 *
 * The answers to the personal questions are spoken aloud, so anyone nearby could hear them. The
 * language starts from the interface language but is chosen separately: answers are checked as
 * text, so it must be the language the person enrolled in.
 *
 * @param props - Busy flag and what to do on confirmation.
 */
export function AloneStep({ busy, onStart }: AloneStepProps) {
  const { language: interfaceLanguage, t } = useTranslation();
  const noticeId = useId();
  const languageId = useId();
  const [language, setLanguage] = useState<Language>(interfaceLanguage);

  const onLanguageChange = (event: ChangeEvent<HTMLSelectElement>) => {
    const value = event.target.value;
    if (isLanguage(value)) {
      setLanguage(value);
    }
  };

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    onStart(language);
  };

  return (
    <form onSubmit={onSubmit} aria-describedby={noticeId}>
      <fieldset disabled={busy}>
        <p id={noticeId}>{t('verification.alone.notice')}</p>
        <label htmlFor={languageId}>{t('language.label')}</label>
        <select id={languageId} value={language} onChange={onLanguageChange}>
          {languages.map((code) => (
            <option key={code} value={code}>
              {t(`language.${code}`)}
            </option>
          ))}
        </select>
        <button type="submit">{t('verification.alone.confirm')}</button>
      </fieldset>
    </form>
  );
}
