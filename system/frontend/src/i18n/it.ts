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
  'admin.title': 'Pannello di amministrazione',
  'admin.users.title': 'Utenti registrati',
  'admin.users.empty': 'Non è ancora registrato nessun utente.',
  'admin.users.name': 'Nome',
  'admin.users.language': 'Lingua',
  'admin.users.delete': 'Elimina',
  'admin.users.confirmDelete': 'Eliminare {name} e tutti i suoi dati di registrazione?',
  'admin.users.confirm': 'Elimina',
  'admin.users.cancel': 'Annulla',
  'admin.users.deleted': 'Utente eliminato.',
  'admin.engine.title': 'Motore Whisper',
  'admin.engine.label': 'Motore',
  'admin.engine.save': 'Cambia motore',
  'admin.demo.title': 'Modalità demo',
  'admin.demo.on': 'Attiva',
  'admin.demo.off': 'Disattiva',
  'admin.thresholds.title': 'Soglie',
  'admin.thresholds.tLow': 'T_low',
  'admin.thresholds.tLowHelp': 'Punteggio vocale sotto il quale si fanno tre domande.',
  'admin.thresholds.tHigh': 'T_high',
  'admin.thresholds.tHighHelp': 'Punteggio vocale da cui basta una sola domanda.',
  'admin.thresholds.tFinal': 'T_final',
  'admin.thresholds.tFinalHelp':
    "Punteggio di identità combinato necessario per accettare l'utente alla fine.",
  'admin.thresholds.save': 'Salva le soglie',
  'admin.thresholds.temporary':
    'Le modifiche sono temporanee: vanno perse quando il backend si riavvia.',
  'admin.thresholds.required': 'Inserisci un numero per ogni soglia.',
  'admin.thresholds.lowAboveHigh': 'T_low non deve essere maggiore di T_high.',
  'admin.saved': 'Impostazioni salvate.',
  'admin.loading': 'Richiesta in corso…',
  'admin.error.decryption_failed': 'I dati salvati non si possono decifrare con la chiave attuale.',
  'admin.error.storage_unavailable':
    "L'archivio dei profili non è raggiungibile. Riprova più tardi.",
  'admin.error.profile_not_found': 'Questo utente non è più registrato.',
  'admin.error.invalid_input': 'La richiesta contiene un valore non valido.',
  'admin.error.engine_unavailable': 'Questo motore Whisper non può funzionare su questa macchina.',
  'admin.error.invalid_thresholds':
    'Le soglie devono essere numeri finiti e T_low non deve essere maggiore di T_high.',
  'admin.error.internal_error': 'Il server non è riuscito a completare la richiesta.',
  'admin.error.generic':
    'La richiesta non è riuscita. Controlla la connessione al backend e riprova.',
};
