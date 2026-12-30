/**
 * Italian dictionary.
 *
 * Typed as {@link Messages}, so a missing or unknown key fails the type check.
 */
import type { Messages } from './en.ts';

export const itMessages: Messages = {
  'app.title': 'Sesame',
  'app.upright': 'Gira il telefono in verticale.',
  'language.label': 'Lingua',
  'language.en': 'Inglese',
  'language.it': 'Italiano',
  'door.label': 'Tieni premuto per parlare',
  'door.holdName': 'Tieni premuta la porta o la barra spaziatrice e di’ nome e cognome.',
  'door.hold': 'Tieni premuta la porta o la barra spaziatrice, parla, poi rilascia.',
  'door.holdNameTouch': 'Tieni premuta la porta e di’ nome e cognome.',
  'door.holdTouch': 'Tieni premuta la porta, parla, poi rilascia.',
  'door.received': 'Ricevuto.',
  'door.listening': 'In ascolto. Rilascia quando hai finito.',
  'door.silence': 'Non ti sento. Parla più forte o più vicino al microfono.',
  'door.unheard': 'Non ti ho sentito. Ripeti, parlando più forte o più vicino al microfono.',
  'door.holdLonger': 'Tieni premuto mentre parli.',
  'door.redo':
    'Registrato. Premi Invio per andare avanti, o tieni di nuovo premuta la porta per rifarlo.',
  'door.redoTouch': 'Registrato. Vai avanti, o tieni di nuovo premuta la porta per rifarlo.',
  'home.admin': 'Admin',
  'home.alone':
    'Per tutta la sessione non deve esserci nessun altro: le risposte si danno a voce alta.',
  'home.mode': 'Che cosa vuoi fare?',
  'home.verification': 'Verifica',
  'home.enrollment': 'Registrazione',
  'home.enrollName':
    'Scrivi nome e cognome come li dirai a ogni accesso. Le domande saranno in italiano.',
  'home.start': 'Inizia',
  'home.listen': 'Riascolta',
  'home.stop': 'Ferma',
  'home.tryIt': 'Prova la verifica',
  'home.cancel': 'Annulla',
  'recorder.permissionRequest': "Consenti l'accesso al microfono quando il browser lo chiede.",
  'recorder.permissionDenied':
    "L'accesso al microfono è stato negato. Consentilo nelle impostazioni del sito, accanto alla barra degli indirizzi, poi riprova.",
  'recorder.unavailable': 'Nessun microfono disponibile in questo browser.',
  'preferences.title': 'Preferenze',
  'preferences.close': 'Chiudi',
  'preferences.theme': 'Tema',
  'preferences.light': 'Chiaro',
  'preferences.dark': 'Scuro',
  'preferences.opening': 'Animazione iniziale',
  'preferences.on': 'Attiva',
  'preferences.off': 'Disattiva',
  'preferences.role': 'Interfaccia mostrata',
  'preferences.user': 'Utente',
  'preferences.admin': 'Admin',
  'preferences.academic': 'Per scopi accademici, la pagina admin è collegata alla pagina utente.',
  'admin.title': 'Pannello di amministrazione',
  'admin.users.title': 'Utenti registrati',
  'admin.users.empty': 'Non è ancora registrato nessun utente.',
  'admin.users.close': 'Chiudi gli utenti',
  'admin.users.search': 'Cerca per nome',
  'admin.users.count': '{total} in tutto',
  'admin.users.found': '{found} su {total}',
  'admin.users.noMatch': 'Nessun utente con questo nome.',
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
  'admin.thresholds.tHighHelp': 'Punteggio vocale da cui si fa il numero minimo di domande, due.',
  'admin.thresholds.tFinal': 'T_final',
  'admin.thresholds.tFinalHelp':
    "Punteggio di identità combinato necessario per accettare l'utente alla fine.",
  'admin.thresholds.tVoice': 'T_voice',
  'admin.thresholds.tVoiceHelp':
    "Punteggio vocale necessario per accettare l'utente, qualunque siano le risposte e le cifre; maggiore di 0 e al massimo 1.",
  'admin.thresholds.save': 'Salva le soglie',
  'admin.thresholds.temporary':
    'Le modifiche sono temporanee: vanno perse quando il backend si riavvia.',
  'admin.thresholds.required': 'Inserisci un numero per ogni soglia.',
  'admin.thresholds.lowAboveHigh': 'T_low non deve essere maggiore di T_high.',
  'admin.thresholds.voiceOutOfRange': 'T_voice deve essere maggiore di 0 e al massimo 1.',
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
  'enrollment.step.questions': 'Domande personali',
  'enrollment.name.label': 'Nome e cognome',
  'enrollment.voice.instructions':
    'Pronuncia nome e cognome in modo chiaro, in un luogo silenzioso, una volta per ogni registrazione.',
  'enrollment.voice.count': 'Registrazione {current} di {total}',
  'enrollment.questions.instructions':
    'Leggi la domanda e registra la risposta a voce. Scegli una risposta che ricorderai: dovrai ripeterla, nella stessa lingua.',
  'enrollment.questions.count': 'Domanda {current} di {total}',
  'enrollment.questions.coercion':
    'Se qualcuno ti costringe ad accedere, rispondi di proposito in modo sbagliato a tutte le domande, con la tua voce di sempre: sembrerà che tu entri come al solito, ma partirà un allarme silenzioso.',
  'enrollment.done.confirmation': 'Registrazione completata. Ora puoi accedere con la tua voce.',
  'enrollment.done.unconfirmed':
    'Ora esiste un profilo con questo nome: molto probabilmente la registrazione è riuscita. Prova ad accedere per averne la certezza.',
  'enrollment.next': 'Avanti',
  'enrollment.back': 'Indietro',
  'enrollment.retry': 'Riprova',
  'enrollment.error.invalid_name': 'Il nome non è valido. Scrivi nome e cognome.',
  'enrollment.error.invalid_language': 'Questa lingua non è supportata.',
  'enrollment.error.profile_exists': 'Esiste già una persona registrata con questo nome.',
  'enrollment.error.storage_unavailable':
    "L'archivio dei profili non è raggiungibile in questo momento. Riprova più tardi.",
  'enrollment.error.internal_error': 'Si è verificato un errore sul server. Riprova più tardi.',
  'enrollment.error.enrollment_not_found': 'Questa registrazione è scaduta. Ricomincia.',
  'enrollment.error.too_many_takes': 'Hai già registrato tutte le ripetizioni necessarie.',
  'enrollment.error.take_not_found': 'Qui non c’è nessuna registrazione da sostituire.',
  'enrollment.error.clip_invalid':
    'Non è stato possibile leggere la registrazione. Registrala di nuovo.',
  'enrollment.error.clip_silent':
    'Nella registrazione non si sente la voce. Parla più vicino al microfono.',
  'enrollment.error.clip_too_short':
    'La registrazione è troppo breve. Registrala di nuovo e parla un po’ più a lungo.',
  'enrollment.error.unknown_question': 'Questa domanda non fa parte della tua registrazione.',
  'enrollment.error.answer_exists': 'Hai già risposto a questa domanda.',
  'enrollment.error.answer_not_found': 'Per questa domanda non c’è nessuna risposta da sostituire.',
  'enrollment.error.answer_empty':
    'Non è stata capita nessuna risposta. Registrala di nuovo e parla chiaramente.',
  'enrollment.error.enrollment_incomplete':
    'Mancano ancora alcuni passi. Completali prima di terminare.',
  'enrollment.error.generic': 'La richiesta non è riuscita. Controlla la connessione e riprova.',
  'verification.countdown': 'Restano {seconds} secondi',
  'verification.digits.instructions':
    'Leggi ad alta voce le cifre qui sotto, una alla volta, prima che scada il tempo.',
  'verification.result.accepted': 'Identità verificata. Accesso consentito.',
  'verification.result.rejected':
    'Accesso negato: non è stato possibile verificare la tua identità.',
  'verification.restart': 'Ricomincia',
  'verification.retry': 'Riprova',
  'verification.loading': 'Attendi…',
  'verification.error.invalid_language': 'Questa lingua non è supportata.',
  'verification.error.session_not_found': 'Questa sessione di verifica non esiste. Ricomincia.',
  'verification.error.step_out_of_order':
    'Questo passo non si può fare ora. Ricomincia la verifica.',
  'verification.error.session_expired': 'Questa sessione di verifica è scaduta. Ricomincia.',
  'verification.error.clip_invalid':
    'Non è stato possibile leggere la registrazione. Registrala di nuovo.',
  'verification.error.clip_silent':
    'Nella registrazione non si sente la voce. Parla più vicino al microfono.',
  'verification.error.clip_too_short':
    'La registrazione è troppo breve. Registrala di nuovo e parla un po’ più a lungo.',
  'verification.error.name_not_recognized':
    'Non è stato capito nessun nome. Ripeti nome e cognome in modo chiaro.',
  'verification.error.name_locked':
    'Questo nome è bloccato temporaneamente dopo troppi tentativi falliti. Riprova più tardi.',
  'verification.error.answer_not_recognized':
    'Non è stata capita nessuna risposta. Registrala di nuovo e parla chiaramente.',
  'verification.error.digits_not_recognized':
    'Non è stata capita nessuna cifra. Leggile di nuovo, una alla volta.',
  'verification.error.storage_unavailable':
    "L'archivio dei profili non è raggiungibile in questo momento. Riprova più tardi.",
  'verification.error.internal_error': 'Si è verificato un errore sul server. Riprova più tardi.',
  'verification.error.generic': 'La richiesta non è riuscita. Controlla la connessione e riprova.',
  'demo.title': 'Analisi demo',
  'demo.voice': 'Punteggio vocale',
  'demo.tLow': 'T_low',
  'demo.tHigh': 'T_high',
  'demo.tVoice': 'T_voice',
  'demo.questions': 'Domande con risposta corretta: {correct} su {asked}',
  'demo.digits': 'Controllo delle cifre',
  'demo.duress': 'Segnale di coercizione (tutte le risposte sbagliate)',
  'demo.spoof': 'Punteggio di spoofing',
  'demo.spoofThreshold': 'Soglia di spoofing',
  'demo.stress': 'Punteggio di stress',
  'demo.stressThreshold': 'Soglia di stress',
  'demo.fused': 'Punteggio combinato',
  'demo.tFinal': 'T_final',
  'demo.passed': 'Superato',
  'demo.failed': 'Non superato',
  'demo.yes': 'Sì',
  'demo.no': 'No',
  'demo.clips.title': 'Che cosa ha ascoltato il sistema',
  'demo.clips.help':
    'Spettrogramma Mel di ogni clip: il tempo va da sinistra a destra, i suoni sono più acuti verso l’alto e più forti dove il colore è più chiaro.',
  'demo.clips.name': 'Nome e cognome',
  'demo.clips.question': 'Domanda {number}',
  'demo.clips.take': 'Nome, registrazione {number}',
  'demo.clips.digits': 'Cifre',
  'demo.clips.seconds': '{seconds} s',
  'demo.clips.image': 'Spettrogramma Mel: {label}',
  'demo.clips.unreadable':
    'Questo browser non riesce a leggere la clip, quindi il suo spettrogramma non è mostrato.',
  'demo.live.title': 'Analisi dal vivo',
  'demo.live.close': 'Chiudi l’analisi',
  'demo.live.off':
    'La modalità demo è disattivata, quindi il sistema non dice che cosa sente né come lo giudica.',
  'demo.live.turnOn': 'Attiva la modalità demo',
  'demo.live.empty':
    'Tieni premuta la porta e parla: qui comparirà l’analisi di ogni clip, a partire dall’ultima.',
  'demo.live.heard': 'Testo sentito',
  'demo.live.spectrogram': 'Spettrogramma Mel',
  'demo.live.answer': 'Controllo della risposta',
  'demo.live.match': 'Corrisponde',
  'demo.live.noMatch': 'Nessuna corrispondenza',
  'demo.live.notComputed': 'Non calcolato in questo passaggio.',
  'demo.live.takeOnly':
    'Le registrazioni del nome non vengono trascritte né valutate: insieme formano, alla fine, l’impronta vocale.',
  'demo.live.textOnly':
    'Durante la registrazione la risposta viene solo trascritta: in questo passaggio non si calcola nessun punteggio.',
  'demo.live.goodHigh': 'Buono se alto.',
  'demo.live.voiceHigh':
    'T_low ({tLow}), T_high ({tHigh}): da T_high in su si fa il minimo di domande.',
  'demo.live.voiceBetween':
    'Tra T_low ({tLow}) e T_high ({tHigh}): più è basso, più domande si fanno.',
  'demo.live.voiceLow':
    'T_low ({tLow}), T_high ({tHigh}): sotto T_low si fa il massimo di domande.',
  'demo.live.voiceMean': 'T_voice ({tVoice}) si controlla solo alla fine, sulla media delle clip.',
  'demo.live.spoofLow': 'Buono se basso. Non supera la soglia ({spoof}).',
  'demo.live.spoofHigh':
    'Buono se basso. Supera la soglia ({spoof}): basta una clip per essere respinti.',
  'demo.live.stressMean':
    'Buono se basso. La soglia ({stress}) si controlla solo alla fine, sulla media delle clip.',
  'demo.live.models': 'Modelli in uso',
  'demo.model.asr': 'Riconoscimento del parlato',
  'demo.model.asrHelp': 'Trascrive quello che viene detto.',
  'demo.model.speaker': 'Voce',
  'demo.model.speakerHelp': 'Confronta la voce con quella registrata.',
  'demo.model.antispoof': 'Anti-spoofing',
  'demo.model.antispoofHelp': 'Cerca voci sintetiche o riprodotte.',
  'demo.model.prosody': 'Stress',
  'demo.model.prosodyHelp': 'Cerca lo stress nel modo di parlare.',
  'demo.model.test': 'Sostituto di prova ({model})',
  'demo.label.question': 'Chi stava parlando davvero?',
  'demo.label.genuine': 'La persona dichiarata',
  'demo.label.enrolledImpostor': 'Un’altra persona registrata',
  'demo.label.outsideImpostor': 'Un impostore non registrato',
  'demo.label.replay': 'Un attacco replay (una registrazione riprodotta)',
  'demo.label.clone': 'Una voce clonata',
  'demo.label.send': 'Invia l’etichetta',
  'demo.label.saved': 'Etichetta salvata.',
  'demo.label.loading': 'Richiesta in corso…',
  'demo.label.error': 'Non è stato possibile salvare l’etichetta. Riprova.',
};
