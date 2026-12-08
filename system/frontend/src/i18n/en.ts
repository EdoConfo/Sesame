/**
 * English dictionary, the reference for every other language.
 *
 * Its keys define {@link MessageKey}: a key used in the code but missing here, or present here but
 * missing from another dictionary, fails the type check.
 */
export const enMessages = {
  'app.title': 'Sesame',
  'language.label': 'Language',
  'language.en': 'English',
  'language.it': 'Italian',
  'recorder.start': 'Start recording',
  'recorder.stop': 'Stop',
  'recorder.retry': 'Record again',
  'recorder.recording': 'Recording: {elapsed} of {max} seconds',
  'recorder.recorded': 'Clip recorded.',
  'recorder.maxLengthReached': 'Maximum length reached: the recording has stopped.',
  'recorder.permissionRequest': 'Allow access to the microphone when your browser asks.',
  'recorder.permissionDenied':
    'Microphone access was denied. Allow it in the site settings, next to the address bar, then try again.',
  'recorder.unavailable': 'No microphone is available in this browser.',
  'recorder.spectrogram': 'Live Mel spectrogram of the microphone',
} as const;

/** Key of a user-facing string. */
export type MessageKey = keyof typeof enMessages;

/** A complete dictionary: one string for every key. */
export type Messages = Readonly<Record<MessageKey, string>>;
