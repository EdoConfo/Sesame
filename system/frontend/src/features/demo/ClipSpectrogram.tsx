/**
 * Picture of the Mel spectrogram of one recorded clip.
 */
import { useEffect, useRef, useState } from 'react';
import {
  clipSpectrogram,
  type ClipSpectrogramData,
} from '../../components/Recorder/clipSpectrogram.ts';
import { useTranslation } from '../../i18n/context.ts';
import { fill } from './format.ts';

/** Props of {@link ClipSpectrogram}. */
export interface ClipSpectrogramProps {
  /** The clip, as recorded by the browser. */
  readonly clip: Blob;
  /** What the clip is, already in the language of the interface, e.g. the name of its step. */
  readonly label: string;
}

/** What came out of a clip: its spectrogram, or null if the browser could not read it. */
interface Outcome {
  readonly clip: Blob;
  readonly spectrogram: ClipSpectrogramData | null;
}

/**
 * Draws a spectrogram with one pixel per frame and band; the style sheet stretches it.
 *
 * Only the text colour of the canvas is used, more opaque where the sound is louder, so silence
 * shows the background.
 */
function draw(canvas: HTMLCanvasElement, { columns }: ClipSpectrogramData): void {
  const width = columns.length;
  const height = columns[0]?.length ?? 0;
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  if (context === null) {
    return;
  }
  const image = context.createImageData(width, height);
  columns.forEach((levels, column) => {
    levels.forEach((level, band) => {
      // Low frequencies at the bottom, as in the usual spectrogram layout.
      const pixel = (height - 1 - band) * width + column;
      image.data[4 * pixel + 3] = Math.round(255 * level);
    });
  });
  context.putImageData(image, 0, 0);
  context.globalCompositeOperation = 'source-in';
  context.fillStyle = getComputedStyle(canvas).color;
  context.fillRect(0, 0, width, height);
}

/**
 * Shows the Mel spectrogram of a clip with its name and length, or a message if the browser cannot
 * read it.
 *
 * The clip is analysed in the page, a little at a time, and is not kept after the component goes.
 *
 * @param props - The clip and its name.
 */
export function ClipSpectrogram({ clip, label }: ClipSpectrogramProps) {
  const { t, language } = useTranslation();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  // The outcome of the clip before says nothing about this one.
  const current = outcome?.clip === clip ? outcome : null;
  const spectrogram = current?.spectrogram ?? null;

  useEffect(() => {
    const controller = new AbortController();
    const finish = (result: ClipSpectrogramData | null) => {
      if (!controller.signal.aborted) {
        setOutcome({ clip, spectrogram: result });
      }
    };
    clipSpectrogram(clip, controller.signal).then(finish, () => finish(null));
    return () => controller.abort();
  }, [clip]);

  useEffect(() => {
    if (canvasRef.current !== null && spectrogram !== null) {
      draw(canvasRef.current, spectrogram);
    }
  }, [spectrogram]);

  const seconds =
    spectrogram === null
      ? null
      : fill(t('demo.clips.seconds'), {
          seconds: new Intl.NumberFormat(language, {
            minimumFractionDigits: 1,
            maximumFractionDigits: 1,
          }).format(spectrogram.seconds),
        });

  return (
    <figure className="clip">
      <figcaption>
        <span>{label}</span>
        {seconds !== null && <span>{seconds}</span>}
      </figcaption>
      {current !== null && spectrogram === null ? (
        <p>{t('demo.clips.unreadable')}</p>
      ) : (
        <canvas
          ref={canvasRef}
          role="img"
          aria-label={fill(t('demo.clips.image'), { label })}
          aria-busy={spectrogram === null}
        />
      )}
    </figure>
  );
}
