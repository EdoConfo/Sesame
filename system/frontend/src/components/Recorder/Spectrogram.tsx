/**
 * Canvas drawing the live Mel spectrogram of the microphone.
 */
import { useEffect, useRef } from 'react';
import { useTranslation } from '../../i18n/context.ts';
import { createMelFilterbank, drawSpectrogramColumn, melBandLevels } from './melSpectrogram.ts';

/** Number of Mel bands drawn: each band is 2 pixels tall on the 128-pixel canvas. */
const melBandCount = 64;

/** Highest frequency drawn, in Hz: the Nyquist frequency of the 16 kHz audio the backend uses. */
const maxFrequency = 8000;

/** Canvas size, in pixels: one column per animation frame, about 5 seconds at 60 frames/s. */
const canvasWidth = 300;
const canvasHeight = 128;

/** Props of {@link Spectrogram}. */
export interface SpectrogramProps {
  /** Analyser of the microphone; nothing new is drawn while it is null. */
  readonly analyser: AnalyserNode | null;
}

/**
 * Draws one spectrogram column per animation frame while an analyser is given.
 *
 * @param props - The analyser to read the spectrum from.
 */
export function Spectrogram({ analyser }: SpectrogramProps) {
  const { t } = useTranslation();
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const context = canvasRef.current?.getContext('2d') ?? null;
    if (analyser === null || context === null) {
      return;
    }
    context.clearRect(0, 0, context.canvas.width, context.canvas.height);
    const spectrum = new Float32Array(analyser.frequencyBinCount);
    const filters = createMelFilterbank({
      binCount: analyser.frequencyBinCount,
      sampleRate: analyser.context.sampleRate,
      bandCount: melBandCount,
      maxFrequency,
    });
    let frame = 0;
    const draw = () => {
      analyser.getFloatFrequencyData(spectrum);
      const levels = melBandLevels(spectrum, filters, analyser.minDecibels, analyser.maxDecibels);
      drawSpectrogramColumn(context, levels);
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [analyser]);

  return (
    <canvas
      ref={canvasRef}
      role="img"
      aria-label={t('recorder.spectrogram')}
      width={canvasWidth}
      height={canvasHeight}
    />
  );
}
