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
  'admin.title': 'Admin panel',
  'admin.users.title': 'Enrolled users',
  'admin.users.empty': 'No user is enrolled yet.',
  'admin.users.name': 'Name',
  'admin.users.language': 'Language',
  'admin.users.delete': 'Delete',
  'admin.users.confirmDelete': 'Delete {name} and all their enrollment data?',
  'admin.users.confirm': 'Delete',
  'admin.users.cancel': 'Cancel',
  'admin.users.deleted': 'User deleted.',
  'admin.engine.title': 'Whisper engine',
  'admin.engine.label': 'Engine',
  'admin.engine.save': 'Switch engine',
  'admin.demo.title': 'Demo mode',
  'admin.demo.on': 'On',
  'admin.demo.off': 'Off',
  'admin.thresholds.title': 'Thresholds',
  'admin.thresholds.tLow': 'T_low',
  'admin.thresholds.tLowHelp': 'Voice score below which three questions are asked.',
  'admin.thresholds.tHigh': 'T_high',
  'admin.thresholds.tHighHelp': 'Voice score from which a single question is enough.',
  'admin.thresholds.tFinal': 'T_final',
  'admin.thresholds.tFinalHelp': 'Fused identity score needed to accept the user at the end.',
  'admin.thresholds.save': 'Save thresholds',
  'admin.thresholds.temporary': 'Changes are temporary: they are lost when the backend restarts.',
  'admin.thresholds.required': 'Enter a number for every threshold.',
  'admin.thresholds.lowAboveHigh': 'T_low must not be greater than T_high.',
  'admin.saved': 'Settings saved.',
  'admin.loading': 'Request in progress…',
  'admin.error.decryption_failed': 'Stored data cannot be decrypted with the current key.',
  'admin.error.storage_unavailable': 'The profile storage cannot be reached. Try again later.',
  'admin.error.profile_not_found': 'This user is no longer enrolled.',
  'admin.error.invalid_input': 'The request holds an invalid value.',
  'admin.error.engine_unavailable': 'This Whisper engine cannot run on this machine.',
  'admin.error.invalid_thresholds':
    'Thresholds must be finite numbers and T_low must not be greater than T_high.',
  'admin.error.internal_error': 'The server could not complete the request.',
  'admin.error.generic': 'The request failed. Check the connection to the backend and try again.',
} as const;

/** Key of a user-facing string. */
export type MessageKey = keyof typeof enMessages;

/** A complete dictionary: one string for every key. */
export type Messages = Readonly<Record<MessageKey, string>>;
