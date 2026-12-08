/**
 * Microphone settings asked of the browser when recording a clip.
 */

/**
 * Audio track constraints: one channel, with every browser processing step turned off.
 *
 * Echo cancellation, noise suppression and automatic gain change the spectrum and the loudness of
 * the voice, which the speaker, anti-spoofing and prosody models rely on (README, Security design).
 */
export const recorderAudioConstraints: MediaTrackConstraints = {
  channelCount: 1,
  echoCancellation: false,
  noiseSuppression: false,
  autoGainControl: false,
};
