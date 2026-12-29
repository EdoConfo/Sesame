/**
 * Tells whether the microphone is picking up a voice, to warn who speaks too softly.
 */
import { useEffect, useState } from 'react';
import { loudness, VOICE } from '../../components/Door/loudness.ts';

/** Silence allowed before the warning, in milliseconds. */
const patienceMilliseconds = 2000;

/** How often the voice is looked for, in milliseconds. */
const listenMilliseconds = 100;

/**
 * Follows the voice during a recording.
 *
 * @param analyser - Analyser of the microphone while recording, null otherwise.
 * @returns False once nobody has been heard for a while, true in every other case.
 */
export function useHearing(analyser: AnalyserNode | null): boolean {
  const [heard, setHeard] = useState(true);

  useEffect(() => {
    if (analyser === null) {
      return;
    }
    const measure = loudness(analyser);
    let last = performance.now();
    const timer = setInterval(() => {
      const now = performance.now();
      // A suspended context always measures silence, which says nothing about the person.
      if (analyser.context.state !== 'running' || measure() > VOICE) {
        last = now;
      }
      setHeard(now - last < patienceMilliseconds);
    }, listenMilliseconds);
    return () => {
      clearInterval(timer);
      setHeard(true);
    };
  }, [analyser]);

  return heard;
}
