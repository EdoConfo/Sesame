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
  'nav.label': 'Main navigation',
  'nav.enrollment': 'Enrollment',
  'nav.verification': 'Verification',
  'nav.admin': 'Admin panel',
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
  'admin.thresholds.tVoice': 'T_voice',
  'admin.thresholds.tVoiceHelp':
    'Voice score needed to accept the user, whatever the answers and the digits; from 0 to 1.',
  'admin.thresholds.save': 'Save thresholds',
  'admin.thresholds.temporary': 'Changes are temporary: they are lost when the backend restarts.',
  'admin.thresholds.required': 'Enter a number for every threshold.',
  'admin.thresholds.lowAboveHigh': 'T_low must not be greater than T_high.',
  'admin.thresholds.voiceOutOfRange': 'T_voice must be between 0 and 1.',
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
  'enrollment.title': 'Enrollment',
  'enrollment.progress': 'Step {current} of {total}',
  'enrollment.step.name': 'Name and language',
  'enrollment.step.voice': 'Voice',
  'enrollment.step.questions': 'Personal questions',
  'enrollment.step.duress': 'Duress answer',
  'enrollment.step.done': 'Done',
  'enrollment.name.instructions':
    'Choose the language you will use to answer, then write your name and surname as you will say them at every access.',
  'enrollment.name.label': 'Name and surname',
  'enrollment.name.start': 'Start enrollment',
  'enrollment.voice.instructions':
    'Say your name and surname clearly, in a quiet place, once for each recording.',
  'enrollment.voice.count': 'Recording {current} of {required}',
  'enrollment.questions.instructions':
    'Read the question and record your answer aloud. Use an answer you will remember: you will have to give it again, in the same language.',
  'enrollment.questions.count': 'Question {current} of {total}',
  'enrollment.duress.explanation':
    'Optionally, record a different answer to use only if someone forces you to access. The system will let you in but will raise a silent alarm.',
  'enrollment.duress.record': 'Record a duress answer',
  'enrollment.duress.skip': 'Skip',
  'enrollment.done.confirmation': 'Enrollment complete. You can now access with your voice.',
  'enrollment.next': 'Next',
  'enrollment.back': 'Back',
  'enrollment.retry': 'Try again',
  'enrollment.loading': 'Please wait…',
  'enrollment.error.invalid_name': 'The name is not valid. Write your name and surname.',
  'enrollment.error.invalid_language': 'This language is not supported.',
  'enrollment.error.profile_exists': 'Someone is already enrolled with this name.',
  'enrollment.error.storage_unavailable':
    'The profile storage cannot be reached right now. Try again later.',
  'enrollment.error.internal_error': 'Something went wrong on the server. Try again later.',
  'enrollment.error.enrollment_not_found': 'This enrollment has expired. Start again.',
  'enrollment.error.too_many_takes': 'You have already recorded all the takes needed.',
  'enrollment.error.clip_invalid': 'The recording could not be read. Record it again.',
  'enrollment.error.clip_silent':
    'No voice was heard in the recording. Speak closer to the microphone.',
  'enrollment.error.clip_too_short':
    'The recording is too short. Record it again and speak a little longer.',
  'enrollment.error.unknown_question': 'This question is not part of your enrollment.',
  'enrollment.error.answer_exists': 'This question has already been answered.',
  'enrollment.error.duress_answer_exists': 'The duress answer has already been recorded.',
  'enrollment.error.answer_empty': 'No answer was understood. Record it again and speak clearly.',
  'enrollment.error.duress_matches_answer':
    'The duress answer must be different from your normal answer. Choose another one.',
  'enrollment.error.enrollment_incomplete':
    'Some steps are still missing. Complete them before finishing.',
  'enrollment.error.generic': 'The request failed. Check your connection and try again.',
  'verification.title': 'Verification',
  'verification.progress': 'Step {current} of {total}',
  'verification.step.name': 'Name',
  'verification.step.questions': 'Personal questions',
  'verification.step.digits': 'Digits',
  'verification.step.result': 'Result',
  'verification.alone.notice':
    'Make sure you are alone for the whole session: you will answer personal questions aloud, and nobody should hear them.',
  'verification.alone.confirm': 'I am alone, start',
  'verification.name.instructions': 'Say your name and surname clearly, as you did at enrollment.',
  'verification.questions.instructions':
    'Read the question and record your answer aloud, in the language you enrolled in, before the time runs out.',
  'verification.questions.count': 'Question {current} of {total}',
  'verification.countdown': '{seconds} seconds left',
  'verification.digits.instructions':
    'Read the digits below aloud, one by one, before the time runs out.',
  'verification.digits.sequence': 'Digits to repeat: {digits}',
  'verification.result.accepted': 'Identity verified. Access granted.',
  'verification.result.rejected': 'Access denied: your identity could not be verified.',
  'verification.restart': 'Start again',
  'verification.next': 'Next',
  'verification.retry': 'Try again',
  'verification.loading': 'Please wait…',
  'verification.error.invalid_language': 'This language is not supported.',
  'verification.error.session_not_found': 'This verification session does not exist. Start again.',
  'verification.error.step_out_of_order':
    'This step cannot be done now. Start the verification again.',
  'verification.error.session_expired': 'This verification session has expired. Start again.',
  'verification.error.clip_invalid': 'The recording could not be read. Record it again.',
  'verification.error.clip_silent':
    'No voice was heard in the recording. Speak closer to the microphone.',
  'verification.error.clip_too_short':
    'The recording is too short. Record it again and speak a little longer.',
  'verification.error.name_not_recognized':
    'No name was understood. Say your name and surname again, clearly.',
  'verification.error.name_locked':
    'This name is temporarily locked after repeated failures. Try again later.',
  'verification.error.answer_not_recognized':
    'No answer was understood. Record it again and speak clearly.',
  'verification.error.digits_not_recognized':
    'No digits were understood. Read them again, one by one.',
  'verification.error.storage_unavailable':
    'The profile storage cannot be reached right now. Try again later.',
  'verification.error.internal_error': 'Something went wrong on the server. Try again later.',
  'verification.error.generic': 'The request failed. Check your connection and try again.',
} as const;

/** Key of a user-facing string. */
export type MessageKey = keyof typeof enMessages;

/** A complete dictionary: one string for every key. */
export type Messages = Readonly<Record<MessageKey, string>>;
