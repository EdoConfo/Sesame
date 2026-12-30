import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { enMessages } from '../../i18n/en.ts';
import { I18nProvider } from '../../i18n/I18nProvider.tsx';
import { languageStorageKey } from '../../i18n/storage.ts';
import { ClipSpectrogram, ClipSpectrograms, type StepClip } from './index.ts';

const decodeAudioData = vi.fn<() => Promise<{ getChannelData: () => Float32Array }>>();
const putImageData = vi.fn<(image: { data: Uint8ClampedArray }) => void>();

/** Half a second of a pure tone, at 16 kHz. */
const samples = Float32Array.from({ length: 8000 }, (_, index) => Math.sin(index / 5));

/** Waits until every clip is drawn or refused. */
async function settle() {
  await waitFor(() =>
    expect(document.querySelectorAll('canvas[aria-busy="true"]')).toHaveLength(0),
  );
  // A clip is no longer busy just before it is drawn: this lets React finish.
  await act(() => Promise.resolve());
}

beforeEach(() => {
  decodeAudioData.mockReset().mockResolvedValue({ getChannelData: () => samples });
  putImageData.mockReset();
  vi.stubGlobal(
    'OfflineAudioContext',
    class {
      decodeAudioData = decodeAudioData;
    },
  );
  vi.stubGlobal('requestAnimationFrame', (callback: () => void) => setTimeout(callback, 0));
  // The test environment has no canvas.
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
    createImageData: (width: number, height: number) => ({
      data: new Uint8ClampedArray(4 * width * height),
    }),
    putImageData,
    fillRect: vi.fn(),
  } as unknown as GPUCanvasContext);
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('ClipSpectrograms', () => {
  it('shows one spectrogram for each clip, with the name of its step', async () => {
    const steps = [
      ['name', 1],
      ['question', 1],
      ['question', 2],
      ['digits', 1],
    ] as const;
    const clips = steps.map(([step, number]): StepClip => ({
      step,
      number,
      clip: new Blob([step]),
      analysis: null,
    }));
    render(
      <I18nProvider>
        <ClipSpectrograms clips={clips} />
      </I18nProvider>,
    );
    await settle();

    expect(screen.getByRole('region', { name: enMessages['demo.clips.title'] })).toBeDefined();
    expect(screen.getAllByRole('img').map((image) => image.getAttribute('aria-label'))).toEqual([
      'Mel spectrogram: Name and surname',
      'Mel spectrogram: Question 1',
      'Mel spectrogram: Question 2',
      'Mel spectrogram: Digits',
    ]);
    expect(putImageData).toHaveBeenCalledTimes(4);
  });
});

describe('ClipSpectrogram', () => {
  it('draws the sound and writes the length in the language of the interface', async () => {
    localStorage.setItem(languageStorageKey, 'it');
    render(
      <I18nProvider>
        <ClipSpectrogram clip={new Blob(['clip'])} label="Take 1" />
      </I18nProvider>,
    );
    await settle();

    expect(screen.getByText('Take 1')).toBeDefined();
    expect(screen.getByText('0,5 s')).toBeDefined();
    const canvas = screen.getByRole<HTMLCanvasElement>('img');
    expect([canvas.width, canvas.height]).toEqual([50, 64]);
    const drawn = putImageData.mock.calls[0]?.[0].data ?? [];
    expect(Math.max(...drawn)).toBe(255);
  });

  it('shows a message for a clip that the browser cannot read, then the next clip', async () => {
    decodeAudioData.mockRejectedValueOnce(new DOMException('No', 'EncodingError'));
    const view = (clip: Blob) => (
      <I18nProvider>
        <ClipSpectrogram clip={clip} label="Take 1" />
      </I18nProvider>
    );
    const { rerender } = render(view(new Blob(['broken'])));
    await settle();
    expect(screen.getByText(enMessages['demo.clips.unreadable'])).toBeDefined();
    expect(screen.queryByRole('img')).toBeNull();

    rerender(view(new Blob(['good'])));
    await settle();
    expect(screen.queryByText(enMessages['demo.clips.unreadable'])).toBeNull();
    expect(putImageData).toHaveBeenCalledOnce();
  });

  it('draws nothing after it is gone', async () => {
    const { unmount } = render(
      <I18nProvider>
        <ClipSpectrogram clip={new Blob(['clip'])} label="Take 1" />
      </I18nProvider>,
    );
    unmount();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(putImageData).not.toHaveBeenCalled();
  });
});
