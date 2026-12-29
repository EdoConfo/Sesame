import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createApiClient } from '../api/client.ts';
import { App } from '../App.tsx';
import { fakeBrowser, restoreBrowser } from '../components/Door/fakeBrowser.ts';
import { choices, defaultLook, look, setLook, type Moment } from '../components/Door/look.ts';
import { enMessages } from '../i18n/en.ts';
import { I18nProvider } from '../i18n/I18nProvider.tsx';
import { languageStorageKey } from '../i18n/storage.ts';
import { preferenceKeys } from '../features/preferences/preferences.ts';
import { defaultColours } from './colours.ts';
import { Customization } from './Customization.tsx';
import { currentColours, customizationKeys, restoreCustomization } from './storage.ts';

/** Source files of the app, tests excluded, keyed by path. */
const sources = import.meta.glob<string>(['../**/*.{ts,tsx}', '!../**/*.test.{ts,tsx}'], {
  query: '?raw',
  import: 'default',
  eager: true,
});

const refusal = 'Light and dark are too similar: the text could not be read.';

function renderSettings(): HTMLElement {
  const { container } = render(
    <I18nProvider>
      <Customization />
    </I18nProvider>,
  );
  return container;
}

/** Lets some time pass, with the frames and the timers in it. */
async function pass(milliseconds: number) {
  await act(() => vi.advanceTimersByTimeAsync(milliseconds));
}

/** Returns the field with the code of a colour; its picker has the same name. */
function codeOf(name: string): HTMLInputElement {
  return screen.getByRole<HTMLInputElement>('textbox', { name });
}

function write(name: string, value: string) {
  fireEvent.change(codeOf(name), { target: { value } });
}

function select(name: string): HTMLSelectElement {
  return screen.getByRole<HTMLSelectElement>('combobox', { name });
}

function doorMode(container: HTMLElement): string | undefined {
  return container.querySelector<HTMLElement>('.door-rig')?.dataset.mode;
}

/** Presses the button of a section that puts back its first values. */
function reset(section: string) {
  const region = screen.getByRole('region', { name: section });
  fireEvent.click(within(region).getByRole('button', { name: 'Reset' }));
}

beforeEach(() => {
  fakeBrowser();
  localStorage.clear();
  restoreCustomization();
});

afterEach(() => {
  cleanup();
  restoreBrowser();
  Reflect.deleteProperty(navigator, 'clipboard');
  localStorage.clear();
  document.documentElement.removeAttribute('style');
  delete document.documentElement.dataset.theme;
  setLook(defaultLook);
});

describe('folder', () => {
  it('is imported only by the entry file', () => {
    const importing = Object.entries(sources)
      .filter(([path]) => !path.startsWith('./'))
      .filter(([, source]) => /from '[^']*\/customization\//.test(source))
      .map(([path]) => path);
    expect(importing).toEqual(['../main.tsx']);
  });
});

describe('Customization', () => {
  it('is at the end of the admin panel, under a title that says it is provisional', async () => {
    localStorage.setItem(preferenceKeys.role, 'admin');
    const replies: Record<string, unknown> = {
      '/api/admin/settings': {
        asr_engine: 'faster_whisper',
        available_engines: ['faster_whisper'],
        demo_mode: false,
        profile: 'fake',
        thresholds: { t_low: 0.35, t_high: 0.7, t_final: 0.55, t_voice: 0.5 },
      },
      '/api/admin/users': { users: [] },
    };
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>(async (input) =>
        Response.json(replies[new URL((input as Request).url).pathname] ?? {}),
      ),
    );
    render(
      <I18nProvider>
        <App client={createApiClient('http://127.0.0.1:8000/api')} tools={<Customization />} />
      </I18nProvider>,
    );
    await pass(6000);
    fireEvent.click(screen.getByRole('button', { name: enMessages['preferences.title'] }));
    await pass(0);

    const titles = within(screen.getByRole('dialog')).getAllByRole('heading', { level: 1 });
    expect(titles.at(-1)?.textContent).toBe('Provisional customization');
  });

  it('follows the language of the app', () => {
    localStorage.setItem(languageStorageKey, 'it');
    renderSettings();
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(
      'Personalizzazioni provvisorie',
    );
  });
});

describe('ColoursForm', () => {
  it('applies a ready palette, shows its contrast and keeps it', () => {
    renderSettings();
    fireEvent.change(select('Ready palette'), { target: { value: 'report' } });

    expect(codeOf('Dark').value).toBe('#1B365D');
    expect(document.documentElement.style.getPropertyValue('--accent')).toBe('#0D9488');
    expect(screen.getByText('Contrast of light on dark').nextSibling?.textContent).toMatch(
      /^\d+\.\d:1 good$/,
    );
    expect(screen.getByText('Contrast of accent on dark').nextSibling?.textContent).toMatch(
      /^\d\.\d:1 low$/,
    );
    expect(JSON.parse(localStorage.getItem(customizationKeys.colours) ?? '')).toEqual(
      currentColours(),
    );
  });

  it('applies a code only once it is complete, with or without its first sign', () => {
    renderSettings();
    write('Accent', '4fc1');
    expect(codeOf('Accent').getAttribute('aria-invalid')).toBe('true');
    expect(currentColours()).toEqual(defaultColours);

    write('Accent', '4fc1b0');
    expect(codeOf('Accent').value).toBe('#4FC1B0');
    expect(codeOf('Accent').getAttribute('aria-invalid')).toBe('false');
    expect(currentColours().accent).toBe('#4FC1B0');
    expect(select('Ready palette').selectedOptions[0]?.textContent).toBe('Custom');
  });

  it('refuses a light and a dark colour too similar', () => {
    renderSettings();
    write('Dark', '#CCCCCC');
    expect(screen.getByRole('alert').textContent).toBe(refusal);
    expect(currentColours()).toEqual(defaultColours);

    // Leaving the field puts back the colour in use.
    fireEvent.blur(codeOf('Dark'));
    expect(screen.queryByRole('alert')).toBeNull();
    expect(codeOf('Dark').value).toBe(defaultColours.dark);
  });

  it('goes back to the first colours', () => {
    renderSettings();
    write('Error', '#AA0000');
    reset('Colours');
    expect(currentColours()).toEqual(defaultColours);
    expect(codeOf('Error').value).toBe(defaultColours.danger);
  });

  it('copies the colours, or says that it could not', async () => {
    renderSettings();
    const button = screen.getByRole('button', { name: 'Copy the colours' });
    // Like a page that is not served from a safe address: there is no clipboard.
    fireEvent.click(button);
    await pass(0);
    expect(button.textContent).toBe('Not copied');

    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    fireEvent.click(button);
    await pass(0);
    expect(button.textContent).toBe('Copied');
    expect(writeText).toHaveBeenCalledWith(
      'Light: #EBEAE6\nDark: #0B1845\nAccent: #FECB3B\nError: #D64545',
    );
    await pass(1500);
    expect(button.textContent).toBe('Copy the colours');
  });
});

describe('LogoForm', () => {
  const labels: Record<Moment, string> = {
    intro: 'Opening',
    speaking: 'While speaking',
    checking: 'During the check',
    granted: 'Access granted',
    denied: 'Access denied',
  };

  it('offers every animation, each with its own name', () => {
    renderSettings();
    for (const [moment, label] of Object.entries(labels) as [Moment, string][]) {
      const names = [...select(label).options].map((option) => option.textContent);
      expect(names).toHaveLength(choices[moment].length);
      expect(new Set(names).size).toBe(names.length);
      expect(names).not.toContain('');
    }
  });

  it('plays the animation just chosen on the small door, then rests', async () => {
    const container = renderSettings();
    fireEvent.change(select('Access granted'), { target: { value: 'slide' } });
    expect(look.granted).toBe('slide');
    expect(doorMode(container)).toBe('granted');

    await pass(8000);
    expect(doorMode(container)).toBe('idle');
  });

  it.each([
    ['Opening', 'intro'],
    ['While speaking', 'recording'],
    ['During the check', 'received'],
    ['Access denied', 'denied'],
  ])('plays again: %s', async (label, mode) => {
    const container = renderSettings();
    const button = screen.getByRole('button', { name: `Play again: ${label}` });
    for (let time = 0; time < 2; time += 1) {
      fireEvent.click(button);
      expect(doorMode(container)).toBe(mode);
      await pass(8000);
      expect(doorMode(container)).toBe('idle');
    }
  });

  it('changes the shape, keeps it and goes back to the first one', () => {
    renderSettings();
    fireEvent.change(screen.getByRole('slider', { name: 'Rotation of the S' }), {
      target: { value: '45' },
    });
    fireEvent.change(select('Decoration'), { target: { value: 'bezel' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Second sliding door' }));

    const chosen = { ...defaultLook, rotation: 45, deco: 'bezel', secondDoor: true };
    expect(look).toEqual(chosen);
    expect(screen.getByText('45°')).toBeDefined();
    expect(JSON.parse(localStorage.getItem(customizationKeys.logo) ?? '')).toEqual(chosen);

    reset('Logo');
    expect(look).toEqual(defaultLook);
    expect(screen.getByText('0°')).toBeDefined();
  });

  it('copies a logo that needs no style sheet, in the colours of the page', async () => {
    const writeText = vi.fn(async (text: string) => void text);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    document.documentElement.dataset.theme = 'dark';
    setLook({ deco: 'bezel' });
    renderSettings();
    fireEvent.click(screen.getByRole('button', { name: 'Copy SVG' }));
    await pass(0);

    const file = new DOMParser().parseFromString(
      writeText.mock.calls[0]?.[0] ?? '',
      'image/svg+xml',
    );
    expect(file.querySelector('parsererror')).toBeNull();
    expect(file.querySelector('[class]')).toBeNull();
    expect(file.querySelector('circle')?.getAttribute('fill')).toBe(defaultColours.light);
  });
});
