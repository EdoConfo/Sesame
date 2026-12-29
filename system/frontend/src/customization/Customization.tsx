/**
 * Provisional settings: colours, animations and shape of the logo, to choose them together.
 *
 * Nothing in the app depends on this folder. To remove it, write the chosen values in `styles.css`
 * and in the settings of the door, then delete the folder, the lines of `main.tsx` that mention it
 * and the `tools` of the app, which nothing else uses.
 */
import { ColoursForm } from './ColoursForm.tsx';
import './customization.css';
import { LogoForm } from './LogoForm.tsx';
import { useTexts } from './texts.ts';

/** Shows every provisional setting, under a title that says so. */
export function Customization() {
  const t = useTexts();
  return (
    <div className="customization">
      <h1>{t('title')}</h1>
      <p>{t('note')}</p>
      <ColoursForm />
      <LogoForm />
    </div>
  );
}
