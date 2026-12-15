# Recording Protocol

This protocol defines how the Sesame team collects voice recordings so that every volunteer is recorded in the same way across computers and sessions.

## 1. Participants and consent

- **Sample size:** **10–20 volunteers** (team members, classmates, and friends), covering both **English** (`en`) and **Italian** (`it`) speakers where possible.
- **Consent first:** Before any microphone is turned on, the participant reads and signs the bilingual consent form ([`consent_form.md`](consent_form.md)), including the separate **YES / NO** checkbox for voice-cloning experiments.
- **Participant codes:** Assign each volunteer a sequential anonymous code (`P01`, `P02`, ..., `P20`). Use only this code in file paths, metadata, and team notes—never write real names in folder names, filenames, logs, or repository issues.
- **Language:** Each participant chooses one enrollment language (`en` or `it`) in Session 1 and keeps the same language in Session 2 so spoken answers can be compared consistently.

### Offline storage of consent forms

- Signed paper forms (or scanned PDFs) and the **code-to-participant key** (linking real name, `PXX` code, and voice-cloning YES/NO choice) are stored **strictly offline** by the team (in a locked folder for paper copies or an encrypted local archive for scans).
- **Never** upload signed consent forms, scans, or the code-to-participant key to GitHub, Supabase, or chat channels.
- If a volunteer withdraws consent, use the offline key to locate their `PXX` folder, immediately delete all clips from the private Supabase bucket and every local `<data_dir>` copy, and remove their entry from the key.
- At the end of the course (after the exam), permanently delete all recordings, derived data, and the offline key.

---

## 2. Environment and microphone setup

- **Room:** Record in a quiet indoor room with closed doors and windows. Avoid fans, air conditioning, and echoey hallways. Keep the speaker alone in the room (or silent bystander) during takes.
- **Microphone position:** Place the microphone **15–20 cm** from the speaker's mouth, slightly off-axis to reduce breath pops and clipping. Keep a consistent posture during a take.
- **Audio format:** **16 kHz, mono, lossless FLAC** (16-bit PCM before encoding).
- **Disable audio filters:** Turn off operating-system and software audio enhancements (echo cancellation, noise suppression, automatic gain control) before recording, because these alter spectral and prosodic voice traits.
- **Level check:** Run a 3-second test sentence before Session 1 to confirm the signal is clearly audible without clipping (peaks well below 0 dBFS).
- **Cross-device metadata:** Record the device and microphone label (for example, `macbook_built_in` or `usb_headset`) for every session. Where feasible, record Session 2 on a **different device or microphone** than Session 1 to evaluate cross-device robustness.

---

## 3. Sessions and takes

Every volunteer completes **2 sessions** on **different days** (at least 24 hours apart) to capture natural day-to-day voice variation. Each session takes about 10–15 minutes.

| Session | Identifier | Timing | Purpose |
| --- | --- | --- | --- |
| Session 1 | `s1` | Day 1 | Enrollment references, baseline answers, first verification takes |
| Session 2 | `s2` | At least 1 day after `s1` | Cross-session (and optionally cross-device) verification takes |

### Phrases and takes per session

Keep a brief pause (~0.5 s) before and after speaking each clip so speech boundaries are clean, and re-record any take with a cough, interruption, or clipping.

1. **Identity claim (name and surname)**
   - **Phrase:** The volunteer's assigned enrolled name and surname (use a consistent fictional test name if the volunteer prefers not to speak their real name on tape).
   - **Takes:** **5 takes** in `s1` (3–5 used to build the enrollment voiceprint and the rest for verification) and **3 takes** in `s2`.
2. **Personal / test questions (answers)**
   - **Phrases:** Each participant is assigned **5 fixed questions**, and one of them is designated for coercion testing. Questions stay fixed between `s1` and `s2`, and answers should be short, natural, and non-sensitive (or agreed test facts so no real secrets are spoken).
   - **Takes:**
     - **Calm speech:** **2 takes** per question in `s1` and **1 take** per question in `s2` (for enrollment answer templates and calm verification).
     - **Coercion (deliberately wrong answer):** **1 take** in `s1` and **1 take** in `s2` answering the designated question **wrong on purpose**, in the calm, natural tone of a normal answer (for example, "Fido" instead of "Rex"). Sesame has no separate duress answer: a user under threat signals coercion by answering every question wrong with their own voice. Agree the wrong answer beforehand and keep it the same in both sessions.
     - **Simulated stress (optional supporting check):** **1 take** in `s2` answering 2 of the assigned questions under mild induced time pressure (for example, a visible 5-second countdown) to evaluate prosodic deviation alongside calm takes.
3. **Random digit strings**
   - **Phrases:** **5 different random 6-digit strings** per session (for example, `4 8 1 9 2 6`), generated freshly for each take and spoken within 10 seconds in the participant's chosen language (`en` or `it`).
   - **Takes:** **1 take** per digit string (**5 takes** per session).

### Naming and storage layout

Store genuine clips locally inside `<data_dir>/recordings/<participant_code>/<session>/` and mirror the same relative path in the private EU Supabase Storage bucket (`recordings/<participant_code>/<session>/`), using descriptive take names such as:

- `name_01.flac` ... `name_05.flac`
- `q<question_id>_calm_01.flac`, `q<question_id>_duress_01.flac`, `q<question_id>_stress_01.flac`
- `digits_01.flac` ... `digits_05.flac`

The coercion takes keep the `duress` file name. A duress answer recorded with the earlier version of this protocol is also a wrong answer to its question, so recordings already made stay valid.

Do **not** store recordings inside the repository.

---

## 4. Attack recording plan

All presentation and impostor attacks follow the same clip structure (name, answers, and random digit strings) and are stored under an `attacks/` prefix rather than `recordings/` so genuine and attack data stay strictly separated.

### 4.1 Replay attack (phone speaker)

- **Source clips:** Select genuine `s1` or `s2` clips (name, correct answers, and digit strings) from at least 5 target participants (covering both quiet and cross-device recordings).
- **Setup:** Play each genuine clip at normal conversational loudness through a **smartphone speaker** held **10–15 cm** from the recording laptop's microphone in the same quiet room used for genuine sessions.
- **Target:** At least **3–5 replay clips per phrase type** (name, answers, digits) for each selected target speaker, recording the playback phone model and laptop microphone in metadata.

### 4.2 Cloned voice attack (TTS / voice cloning)

- **Consent gate:** Generate cloned clips **only for participants who explicitly ticked YES** on the separate voice-cloning checkbox in [`consent_form.md`](consent_form.md). Never use audio from participants who ticked NO or left the option blank.
- **Reference audio:** Use clean `s1` genuine recordings of the consenting participant as enrollment/conditioning reference for the external cloning model.
- **Generated phrases:** Synthesize the target speaker's name, correct answers to their assigned questions, and fresh 6-digit strings in their enrolled language (`en` or `it`).
- **Isolation:** Keep cloning tools outside the Sesame Python environment and label every generated file with the target `PXX` code and cloning method under `attacks/`.

### 4.3 Informed impostor attack

- **Setup:** A different speaker (another volunteer or a team member) speaks a target participant's **exact name**, **correct answers**, and **6-digit strings** in their own natural voice (without trying to disguise or imitate the voice artificially, unless separately noted as a vocal imitation test).
- **Takes:** For each target speaker, record **at least 2 different impostor speakers** (ideally including same-gender and different-gender pairings) completing 1 full verification attempt (1 name take, 3 answer takes, 1 digit-string take).
- **Naive impostor baseline:** Unmatched pairs formed offline between different participants' genuine clips cover the naive-impostor (wrong voice, wrong answers) evaluation cell without extra recordings.

---

## 5. Session checklist

Before finishing a volunteer's session, confirm:

- [ ] Signed consent form checked (and voice-cloning YES/NO choice noted in the offline key)
- [ ] Anonymous `PXX` code used everywhere; no real names in filenames or metadata
- [ ] Audio settings verified (16 kHz, mono, FLAC, OS/browser enhancements off, no clipping)
- [ ] All takes for `name`, `answers`, and `digits` recorded and reviewed
- [ ] Clips saved under `<data_dir>/recordings/<participant_code>/<session>/` and uploaded to the private EU bucket
