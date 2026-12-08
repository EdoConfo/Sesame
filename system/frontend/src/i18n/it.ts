/**
 * Italian dictionary.
 *
 * Typed as {@link Messages}, so a missing or unknown key fails the type check.
 */
import type { Messages } from './en.ts';

export const itMessages: Messages = {
  'app.title': 'Sesame',
  'language.label': 'Lingua',
  'language.en': 'Inglese',
  'language.it': 'Italiano',
  'recorder.start': 'Inizia a registrare',
  'recorder.stop': 'Ferma',
  'recorder.retry': 'Registra di nuovo',
  'recorder.recording': 'Registrazione: {elapsed} di {max} secondi',
  'recorder.recorded': 'Clip registrata.',
  'recorder.maxLengthReached': 'Durata massima raggiunta: la registrazione si è fermata.',
  'recorder.permissionRequest': "Consenti l'accesso al microfono quando il browser lo chiede.",
  'recorder.permissionDenied':
    "L'accesso al microfono è stato negato. Consentilo nelle impostazioni del sito, accanto alla barra degli indirizzi, poi riprova.",
  'recorder.unavailable': 'Nessun microfono disponibile in questo browser.',
  'recorder.spectrogram': 'Spettrogramma Mel del microfono in tempo reale',
};
