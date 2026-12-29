/**
 * Plays a recorded clip to the person who made it, without sending it anywhere.
 */
import { useCallback, useEffect, useRef, useState } from 'react';

/** What {@link usePlayback} gives to the screen. */
export interface PlaybackControls {
  /** True while the clip is playing. */
  readonly playing: boolean;
  /** Plays the clip from the start, or stops it. */
  readonly toggle: () => void;
  /** Stops the clip, if it is playing. */
  readonly stop: () => void;
}

/**
 * Plays one clip at a time; another clip, or leaving the page, ends the playback.
 *
 * @param clip - The clip on the screen, or null if there is none.
 * @returns Whether it is playing and the actions to drive it.
 */
export function usePlayback(clip: Blob | null): PlaybackControls {
  const player = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);

  const stop = useCallback(() => {
    if (player.current === null) {
      return;
    }
    player.current.pause();
    URL.revokeObjectURL(player.current.src);
    player.current = null;
    setPlaying(false);
  }, []);

  useEffect(() => stop, [clip, stop]);

  const toggle = () => {
    if (player.current !== null) {
      stop();
      return;
    }
    if (clip === null) {
      return;
    }
    const audio = new Audio(URL.createObjectURL(clip));
    // A player stopped by hand also reports a failure: it must not stop the one after it.
    const end = () => {
      if (player.current === audio) {
        stop();
      }
    };
    audio.onended = end;
    audio.onerror = end;
    player.current = audio;
    setPlaying(true);
    audio.play().catch(end);
  };

  return { playing, toggle, stop };
}
