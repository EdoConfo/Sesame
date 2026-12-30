<div align="center">

# 🎙️ Sesame

### Voice biometric verification resistant to spoofing and coercion

*Say your name. Answer the questions. Repeat the digits. Your voice is the key.*

<br/>

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![PyTorch](https://img.shields.io/badge/PyTorch-EE4C2C?logo=pytorch&logoColor=white)
![SpeechBrain](https://img.shields.io/badge/SpeechBrain-ECAPA--TDNN-4B8BBE)
![Whisper](https://img.shields.io/badge/Whisper-ASR-412991)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Windows-lightgrey)
![Supabase](https://img.shields.io/badge/Supabase-PostgreSQL-3FCF8E?logo=supabase&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-green)

**Biometric Systems**<br/>
MSc in Computer Science<br/>
Sapienza University of Rome<br/>
Prof. Maria De Marsico<br/>
A.Y. 2026/2027

<br/>

**[🗺️ Task graph](https://edoconfo.github.io/Sesame/task-graph/)**: who is working on what, and what can start next

</div>

---

## 📖 Table of contents

- [Overview](#-overview)
- [How it works](#-how-it-works)
- [System architecture](#-system-architecture)
- [Repository structure](#-repository-structure)
- [Pipeline architecture](#-pipeline-architecture)
- [Decision logic](#-decision-logic)
- [Threat model](#-threat-model)
- [Security design](#-security-design)
- [Technologies and models](#-technologies-and-models)
- [Original work and third-party components](#-original-work-and-third-party-components)
- [Datasets](#-datasets)
- [Evaluation](#-evaluation)
- [Connection to the course](#-connection-to-the-course)
- [Privacy and ethics](#-privacy-and-ethics)
- [Team](#-team)
- [References](#-references)
- [License](#-license)

---

## 🔍 Overview

**Sesame** is a voice-based biometric verification system. To get access, a user:

1. says their **name and surname** (identity claim);
2. answers **two or three personal questions**, drawn at random from the ones they answered at enrollment: the less certain the system is about the voice, the more questions it asks;
3. repeats a **sequence of random digits** generated on the spot.

The system checks **who** is speaking (voice traits: timbre, pitch, intonation, pronunciation), **what** they say (the answers and digits must match), whether the voice is **live and human**, and whether the speaker may be **under threat**.

> [!IMPORTANT]
> Sesame is designed to stop three kinds of forced access:
> - **Replay attacks**: playing back a recording of the victim.
> - **Synthetic voices**: text-to-speech and voice cloning (deepfakes).
> - **Coercion**: the real user forced to authenticate under threat.

Voice and knowledge are verified **in the same gesture**: knowing the answers is not enough without the right voice, and the right voice is not enough without the right answers.

> [!NOTE]
> **Languages.** The interface and the spoken prompts are in **English** by default and can be switched to **Italian**. The language is chosen at enrollment and kept for that user: answers are checked as text, so they must be given in the same language they were enrolled in. Voice verification itself does not depend on the language.

---

## ⚙️ How it works

The system has two phases: **enrollment** (once per user) and **verification** (at every access).

### 1 · Enrollment

```mermaid
flowchart LR
    A(["👤 New user"]) --> B["Says name + surname<br/>3–5 times"]
    B --> C["Answers N personal questions<br/>assigned at random from a pool of 50"]
    C --> D["Pre-processing<br/>normalization · VAD"]
    D --> E1["ECAPA-TDNN<br/>name voiceprint +<br/>one embedding per answer"]
    D --> E2["Whisper<br/>answer transcripts"]
    D --> E3["openSMILE<br/>calm prosodic profile"]
    E1 -- "encrypted" --> F[("🔐 User profile<br/>Supabase")]
    E2 -- "normalized + hashed" --> F
    E3 --> F
```

There is **no separate duress answer** to record: a user under threat signals coercion at verification by answering every question **wrong on purpose** (see [Decision logic](#-decision-logic)).

The stored profile contains **no raw audio, no answer and no name in clear text**:

| Item | How it is stored | Used for |
| --- | --- | --- |
| **Claimed name** | Keyed hash (HMAC) for lookup, plus a copy encrypted on the device | Finding the profile; the admin list of users |
| **Name voiceprint** | Average of 3–5 embeddings, encrypted | First voice check |
| **Answer embeddings** | One embedding per answered question, encrypted | Voice check on each answer |
| **Question IDs** | The N questions assigned to the user, in clear | Knowing what to ask |
| **Expected answers** | Normalized, then hashed with scrypt and a salt | Content check without exposing the answer |
| **Prosodic baseline** | Pitch, speaking rate, energy, pauses in calm conditions | Stress detection |

### 2 · Verification

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant S as Sesame
    U->>S: Says name + surname
    S->>S: Score the voice against the name voiceprint
    S->>S: Pick 2–3 of the user's questions at random
    loop for each question
        S->>U: Show question (with time limit)
        U->>S: Spoken answer
        S->>S: Run the checks on the clip
    end
    S->>U: Show random digits (10 s to repeat)
    U->>S: Spoken digits
    S->>S: Fuse all scores
    S-->>U: Accept · Reject · Accept + silent alarm
```

> [!NOTE]
> The outcome is shown **only at the end**: no intermediate step reveals whether it failed.

Every clip goes through **four checks in parallel**:

```mermaid
flowchart TD
    A["🎧 Audio clip"] --> P["Pre-processing<br/>16 kHz mono · normalization · VAD"]
    P --> Q1["🗣️ Who is speaking?<br/><b>Speaker verification</b><br/>ECAPA-TDNN · cosine similarity"]
    P --> Q2["📝 What is being said?<br/><b>Content verification</b><br/>Whisper · normalization · hash match"]
    P --> Q3["🛡️ Is it a live human voice?<br/><b>Anti-spoofing</b><br/>AASIST"]
    P --> Q4["⚠️ Is the speaker under stress?<br/><b>Anti-coercion</b><br/>openSMILE eGeMAPS"]
    Q1 --> F{{"⚖️ Score fusion<br/>and decision"}}
    Q2 --> F
    Q3 --> F
    Q4 --> F
```

---

## 🏗️ System architecture

Sesame is split into a **web frontend** and a **Python backend** that talk only through an HTTP API. The backend follows a **hexagonal architecture** (ports and adapters): the rules of the system never depend on a specific model, library or database.

```mermaid
flowchart LR
    subgraph FE["🖥️ Frontend"]
        UI["Enrollment · Access · Admin<br/>hold to speak · live analysis · EN / IT"]
    end
    subgraph BE["⚙️ Backend · Python"]
        API["API<br/>FastAPI · OpenAPI · Swagger"]
        SVC["Services<br/>enrollment · verification · admin"]
        DOM["Domain<br/>step-up · fusion · lockout · decoys · normalization"]
        PORTS["Ports<br/>contracts"]
        ADP["Adapters<br/>ECAPA · GMM-UBM · Whisper · AASIST<br/>openSMILE · VAD · crypto · storage"]
    end
    DB[("☁️ Supabase<br/>PostgreSQL · private Storage")]
    UI -- "HTTP / JSON" --> API
    API --> SVC
    SVC --> DOM
    SVC --> PORTS
    ADP -. implements .-> PORTS
    ADP --> DB
```

| Layer | Contains | Depends on |
| --- | --- | --- |
| **Domain** | The rules: step-up, score fusion, lockout, decoy questions, text normalization | Nothing |
| **Ports** | Contracts for what the domain needs: speaker encoder, transcriber, spoof detector, prosody analyzer, storage, crypto | Domain models only |
| **Adapters** | Concrete implementations of each port, each with a fake version for tests | Ports and external libraries |
| **Services** | Use cases that combine domain and ports: enrollment, verification, administration | Domain and ports |
| **API** | HTTP endpoints, request and response schemas, choice of adapters from the configuration | Services |
| **Frontend** | User interface, generated API client, English and Italian texts | API schema only |

- **Swappable components.** Changing the Whisper engine, the speaker model or the database means choosing another adapter: nothing else changes.
- **Testable without the frontend.** The backend publishes its OpenAPI schema and an interactive **Swagger UI**: every endpoint, including audio uploads, can be called from the browser with prerecorded clips.
- **One contract between the two halves.** The frontend types are generated from the OpenAPI schema, so a change in the API is caught at build time.

---

## 📁 Repository structure

The repository holds three projects: the **system**, the **report** and the **slides**. They share material only through `assets/`.

```
Sesame/
├── system/              # the working system
│   ├── backend/         # Python 3.11 · FastAPI · domain, ports, adapters, services, API
│   ├── frontend/        # React · TypeScript · Vite
│   ├── supabase/        # database migrations with Row Level Security
│   └── experiments/     # evaluation scripts
├── report/              # LaTeX report
├── slides/              # LaTeX Beamer presentation
├── assets/              # shared by report and slides
│   ├── generated/       # figures and results written by the experiments
│   ├── diagrams/        # architecture and flow diagrams
│   └── references.bib   # bibliography
├── docs/                # setup guide, consent form, recording protocol
└── scripts/             # development tools and download helpers
```

Results flow one way: the **experiments** write figures and numbers to `assets/generated/`, and the report and the slides include them from there. No result is typed by hand, so re-running an experiment and rebuilding updates every document.

---

## 🧩 Pipeline architecture

| Module | Task | Technique | Output |
| --- | --- | --- | --- |
| **Acquisition** | Record audio from the microphone | 16 kHz, mono, browser audio filters disabled | Audio clip |
| **Pre-processing** | Clean the signal | Volume normalization, Silero VAD | Clean speech |
| **ASR** | Understand *what* is said | Whisper, with a switchable engine (faster-whisper or mlx-whisper) | Text + timestamps |
| **Content check** | Is the answer correct? Are the digits right? | Text normalization, then scrypt hash comparison | Match / no match |
| **Speaker verification** | Is it the same person? | ECAPA-TDNN embeddings + cosine similarity; baseline MFCC + GMM-UBM | Identity score |
| **Anti-spoofing** | Live voice or replay / synthetic? | AASIST trained on ASVspoof | Bona fide score |
| **Anti-coercion** | Is the speaker forced? | Every answer deliberately wrong with a matching voice; eGeMAPS prosodic features vs. calm baseline as a supporting signal | Coercion flag |
| **Fusion** | Final decision | Score normalization (min-max or z-score), step-up thresholds, then threshold on the fused identity score | Accept / Reject / Alarm |
| **Interface** | Enrollment, access, demo | Web app in React and TypeScript, talking to the backend API: a single screen with a vault door to hold while speaking, on a computer or a phone, in English or Italian | — |
| **Admin panel** | Run and tune the system | List and delete the enrolled users, switch Whisper engine, turn demo mode on or off, adjust thresholds | — |

All tunable parameters (number of questions assigned and asked, thresholds, time limits, attempts before lockout, language) live in a **configuration file**, so they can be calibrated without changing the code.

---

## ⚖️ Decision logic

The identity score on the name decides **how many questions** to ask. Two thresholds split it into three zones:

```mermaid
flowchart TD
    N(["Name + surname"]) --> S{"Identity score<br/>on the name"}
    S -- "≥ T_high" --> Q1["2 questions"]
    S -- "between T_low and T_high" --> Q2["2–3 questions"]
    S -- "< T_low" --> Q3["3 questions<br/>(same path as uncertain users)"]
    Q1 --> D["Random digits"]
    Q2 --> D
    Q3 --> D
    D --> G1{"Digits<br/>correct?"}
    G1 -- No --> R(["❌ Reject"])
    G1 -- Yes --> G2{"All clips<br/>bona fide?"}
    G2 -- No --> R
    G2 -- Yes --> GV{"Voice score<br/>of the session ≥ T_voice?"}
    GV -- No --> R
    GV -- Yes --> GW{"Every answer<br/>wrong?"}
    GW -- Yes --> AL(["🚨 Accept + silent alarm"])
    GW -- No --> G3{"Fused identity score<br/>(voice score + share of correct answers<br/>+ digit check) ≥ T_final?"}
    G3 -- No --> R
    G3 -- Yes --> G4{"Stress<br/>detected?"}
    G4 -- Yes --> AL
    G4 -- No --> AC(["✅ Accept"])
```

The checks run in this order:

1. **Wrong digits** or a **spoofed clip**: reject.
2. **Voice below `T_voice`**, checked on its own before any fusion: reject, whatever the answers. Knowing the answers never makes up for a voice that does not match.
3. **Matching voice and every answer wrong**: apparent access with a **silent alarm**. This is how a user under threat signals coercion: the real user acting freely is very unlikely to miss every question, while under threat it is easy to do on purpose, and a wrong answer ("Fido" instead of "Rex") sounds like a normal one.
4. **Fused identity score below `T_final`**: reject. With some answers right and some wrong, the fused score decides.
5. **Stress detected**: apparent access with a silent alarm.
6. Otherwise: **accept**.

- **At least two questions are always asked**: the name is the easiest sample to record without the user knowing, and with a single question one forgotten answer would be enough to raise the alarm.
- The number of questions depends **only on the score on the name**, never on the answers: a number that changed after a wrong answer would tell an attacker which answers were wrong before the end.
- A user with a very low score still gets **three questions**, so a sure rejection looks the same as an uncertain case from outside.
- The silent alarm looks **exactly like an accept** from outside: same screens, same wording, same timing.
- Scores from different clips are **normalized** before being fused, so that no single clip dominates the decision.
- After **3 failed attempts** the name is locked for 5 minutes.

> [!NOTE]
> Thresholds are not invented: `T_low`, `T_high`, `T_voice` and `T_final` are calibrated on our recordings, starting from the **Equal Error Rate** (EER) point or a target **False Acceptance Rate** (FAR).

---

## 🛡️ Threat model

| Attack | Example | Countermeasure |
| --- | --- | --- |
| **Replay** | Recording of the victim from a call or a video | **Random digits** generated at access time, valid once and within 10 s: an older recording cannot contain them. **Random questions** from a personal pool. Anti-spoofing detects replay traces. |
| **Synthetic voice** | TTS or voice cloning trained on the victim's audio | Anti-spoofing model trained on ASVspoof. **Time limits** make generating audio on the fly hard. |
| **Impostor** | Someone imitating the victim's voice | Speaker verification on every clip, with calibrated thresholds. |
| **Knowledge theft** | Attacker knows the victim's answers | Not enough: the voice is checked **on its own** against `T_voice` before any fusion, so right answers and digits never make up for a voice that does not match. |
| **Coercion** | Victim forced to authenticate under threat | The victim answers **every question wrong on purpose**: with a matching voice this grants apparent access and raises a silent alarm. Prosodic stress detection as a supporting signal. |
| **Brute force** | Repeated attempts on the same name | Lock after 3 failed attempts, 5-minute wait. |
| **User enumeration** | Probing which names are registered | An unregistered name follows the same path, with **decoy questions** that stay the same for that name, and gets locked like the others. |
| **Template theft** | Stealing the user database, or a breach of the online database | Embeddings are encrypted **on the device** before upload and answers are hashed: the online database holds no readable biometric data and never the encryption key. Reference to *cancelable biometrics*. |
| **Eavesdropping** | Someone nearby hears the spoken answers | The interface asks the user to be alone for the whole session. Digits are never reused. |

> [!WARNING]
> **Stress detection from voice is an open research problem.** Anxiety, a cold or a noisy room also change the voice. For this reason **deliberately wrong answers are the primary defence** against coercion, and prosodic analysis is evaluated separately as a supporting signal only.

> [!WARNING]
> **Known limits.** The number of questions reveals something about the score (two questions mean a high score): it is the price of adaptive step-up. Wrong answers signal coercion only to a coercer who does not know the right ones: one who already knows the victim's answers notices the wrong ones. A genuine user who forgets every answer asked raises the alarm by mistake (a false alarm). The encryption key is kept on each team computer: whoever steals both a laptop and the database credentials can decrypt the embeddings. A cold, a different microphone or background noise change the voice and increase the share of genuine users rejected; the gradual template update only partly compensates for it.

---

## 🔐 Security design

| Measure | What it does |
| --- | --- |
| **Decision only at the end** | No step reveals whether it failed. |
| **One-time digit challenge** | Digits generated with a cryptographically secure generator, valid once, time limit measured by the server. |
| **No raw audio stored** | The system keeps only embeddings, encrypted on the device with a local key (Fernet). |
| **Encrypt before upload** | Embeddings leave the computer already encrypted: the online database only ever sees ciphertext and hashes. |
| **Shared database** | All team computers use the same online database, so a user enrolled on one computer can log in from any other. |
| **Answers as passwords** | Normalized and hashed with scrypt and a salt, never stored in clear. |
| **Decoy questions** | Unregistered names cannot be told apart from registered ones. |
| **Lockout** | 3 failed attempts lock the name for 5 minutes. |
| **Browser filters disabled** | Echo cancellation, noise suppression and automatic gain would alter the voice. |
| **Template update** | After an access with a very high score, the stored voiceprint is adjusted slightly, to follow slow changes in the voice. |
| **Cross-device** | Enrolling on one device must allow access from another: the system is evaluated across the different microphones of the team. |

---

## 🧠 Technologies and models

| Area | Tools |
| --- | --- |
| Language | Python |
| Deep learning | PyTorch, torchaudio |
| Audio and features | librosa, openSMILE, Silero VAD |
| Speaker verification | SpeechBrain (ECAPA-TDNN), scikit-learn (GMM-UBM baseline) |
| Speech recognition | Whisper via faster-whisper (all platforms) or mlx-whisper (Apple Silicon) |
| Anti-spoofing | AASIST |
| Security | cryptography (Fernet), scrypt |
| Backend API | FastAPI, Pydantic, OpenAPI and Swagger UI |
| Interface | React, TypeScript, Vite |
| Storage | Supabase: PostgreSQL for users and logs, private Storage bucket for experiment recordings |
| Evaluation | NumPy, scikit-learn, Matplotlib |

<details>
<summary><b>🗣️ ECAPA-TDNN — speaker verification</b></summary>
<br/>

**ECAPA-TDNN** (*Emphasized Channel Attention, Propagation and Aggregation in Time Delay Neural Network*) is a neural network that turns a speech clip of any length into a fixed-size vector, the **speaker embedding**, that captures *who* is speaking regardless of *what* they say.

- Its input is a sequence of **80 Mel filterbank** features: the speech spectrum on a perceptual scale.
- Built on a TDNN (1D convolutions over time) with **Squeeze-and-Excitation** blocks that weigh the most informative channels.
- **Multi-layer feature aggregation** combines shallow and deep features.
- **Attentive statistics pooling** focuses on the frames that matter most for identity.
- We use the SpeechBrain model pre-trained on **VoxCeleb** (about 7,000 speakers), which outputs 192-dimensional embeddings. It works on voices it has never heard, so it needs no training on ours.

Two clips are compared with **cosine similarity**: the closer to 1, the more likely they come from the same speaker.

$$\text{score}(a, b) = \frac{a \cdot b}{\lVert a \rVert \, \lVert b \rVert}$$

</details>

<details>
<summary><b>📊 MFCC + GMM-UBM — classical baseline</b></summary>
<br/>

The traditional speaker verification approach, used as a reference to measure how much deep embeddings improve results.

- **MFCC** (*Mel-Frequency Cepstral Coefficients*) describe the short-term spectral envelope of speech on a perceptual (mel) scale.
- A **Universal Background Model** (UBM) is a Gaussian Mixture Model trained on many speakers: it models "speech in general".
- Each user's model is obtained by **MAP adaptation** of the UBM to their enrollment data.
- The score is the **log-likelihood ratio** between the user model and the UBM.

</details>

<details>
<summary><b>📝 Whisper — speech recognition</b></summary>
<br/>

**Whisper** is an open-source (MIT licence) **speech-to-text** model by OpenAI: an encoder-decoder Transformer trained on about 680,000 hours of multilingual audio. It runs **locally**: audio is transcribed on the machine that records it.

> [!NOTE]
> Whisper understands **what** is said, not **who** says it. It does not identify the speaker: that is the job of ECAPA-TDNN.

In Sesame, Whisper:

- **transcribes answers and digits**, so they can be checked;
- makes the **random questions and digits** an effective defence against replay: without content checks, any recording of the victim would pass;
- tells **right answers from deliberately wrong ones**, the signal of coercion;
- provides **word timestamps**, useful to measure pauses and speaking rate for stress analysis.

Two interchangeable engines, selectable from the admin panel depending on the operating system and the test being run, both using the largest models a laptop can run (large-v3 family):

| Engine | Runs on | Notes |
| --- | --- | --- |
| **faster-whisper** | macOS, Windows, Linux | Re-implementation on CTranslate2, fast on CPU |
| **mlx-whisper** | macOS with Apple Silicon | Uses the Apple GPU through MLX |

</details>

<details>
<summary><b>🛡️ AASIST — anti-spoofing</b></summary>
<br/>

**AASIST** (*Audio Anti-Spoofing using Integrated Spectro-Temporal graph attention networks*) is a countermeasure model that decides whether a clip is **bona fide** (live human speech) or **spoofed** (replayed or synthetic).

- Works directly on the **raw waveform**, with a RawNet2-style front-end.
- Uses **graph attention** over spectral and temporal features to find the artefacts that synthesis and replay leave behind.
- Trained and evaluated on the **ASVspoof** challenge datasets.

</details>

<details>
<summary><b>⚠️ openSMILE eGeMAPS — prosody and stress</b></summary>
<br/>

**openSMILE** is a toolkit for extracting audio features. **eGeMAPS** (*extended Geneva Minimalistic Acoustic Parameter Set*) is a standard set of 88 voice parameters designed for emotion and paralinguistic analysis, including:

- **pitch** (F0) and its variability;
- **jitter** and **shimmer** (micro-variations in frequency and amplitude);
- **loudness**, speaking rate and pauses.

At verification, these features are compared with the user's **calm baseline** recorded at enrollment: large deviations may suggest stress.

</details>

<details>
<summary><b>🔐 Fernet and scrypt — protecting stored data</b></summary>
<br/>

- **Fernet** (from the `cryptography` library) is symmetric authenticated encryption: embeddings are encrypted on the device with a key shared only among the team computers (never in this repository, never in the online database) and cannot be read or altered without it.
- **scrypt** is a password-hashing function designed to be slow and memory-hungry, so guessing answers by brute force is expensive. Each answer gets its own random **salt**.
- Because a hash matches only identical text, answers are **normalized** before hashing, both at enrollment and at access: lower case, no accents, no articles, no punctuation, no extra spaces, and number words turned into digits ("seven" or "sette" → "7"). This way small transcription differences do not reject a genuine user.
- The remaining false rejections caused by transcription errors are **measured** in the evaluation.

</details>

<details>
<summary><b>✂️ Silero VAD — voice activity detection</b></summary>
<br/>

**Silero VAD** (*Voice Activity Detection*) finds the parts of the clip that contain speech and cuts silence and pauses before every other module.

</details>

---

## 🧾 Original work and third-party components

Sesame builds on pre-trained models and established libraries, and adds its own system design, decision logic, security layer and evaluation. In the code the boundary is explicit: **third-party libraries are used only inside `adapters/`**, while `domain/` and `services/` contain only our own code.

| Component | Reused (third-party) | Our own work |
| --- | --- | --- |
| Speaker verification | ECAPA-TDNN pre-trained weights (SpeechBrain) | Enrollment templates, per-answer embeddings, scoring, template update |
| Classical baseline | Gaussian mixtures and MFCC extraction (scikit-learn, librosa) | UBM training, MAP adaptation, log-likelihood ratio scoring |
| Speech recognition | Whisper models (faster-whisper, mlx-whisper) | Engine abstraction, English and Italian normalization, number-word handling |
| Anti-spoofing | AASIST architecture and pre-trained weights | Integration in the pipeline, evaluation on our own replay and cloning attacks |
| Stress detection | openSMILE eGeMAPS feature extraction | Calm baseline, deviation scoring, coercion logic |
| Voice activity | Silero VAD | Pre-processing pipeline |
| Security primitives | Fernet (`cryptography`), scrypt | Key handling, encrypt-before-upload, answer hashing scheme |
| Storage and API | Supabase, FastAPI | Database schema, access rules, API design |
| Decision logic | — | Step-up, score normalization and fusion, digit challenge, lockout, decoy questions |
| Interface | — | Enrollment and access flows, animated door, Mel spectrogram, analysis and admin panels |
| Evaluation | NumPy, scikit-learn, Matplotlib | Protocols, data collection, all experiments and plots |

---

## 🗂️ Datasets

| Use | Dataset | Notes |
| --- | --- | --- |
| **Main evaluation** | **Our own recordings**, 10–20 people | Team, classmates and friends; several sessions on different days and different devices; replay and cloned-voice attacks recorded by us. Stored in a private bucket with consent, deleted at the end of the project |
| Anti-spoofing | **ASVspoof 2019** (LA and PA), **ASVspoof 5** | LA = synthetic speech, PA = replay; standard benchmark for AASIST |
| Stress and emotion | **RAVDESS**, **CREMA-D** | Acted emotions, not real threat: a stated limitation |

---

## 📈 Evaluation

Every combination of **voice** and **knowledge** is tested, plus the presentation attacks:

| | Right answers | Wrong answers |
| --- | --- | --- |
| **Genuine voice** | Genuine user → must be accepted | Some answers wrong → decided by the fused score; every answer wrong → accepted with silent alarm (coercion) |
| **Impostor voice** | Informed impostor → must be rejected | Naive impostor → rejected |
| **Replayed voice** | Recording of the genuine user → must be rejected | — |
| **Cloned voice** | TTS imitation of the genuine user → must be rejected | — |

| What | Metrics |
| --- | --- |
| **Speaker verification** | FAR, FRR, **EER**, ROC and DET curves; ECAPA-TDNN vs. GMM-UBM on the same data |
| **Effect of the questions** | EER with name + surname only vs. name + 1, 2 or 3 answers |
| **Score fusion** | EER of the fused score with and without score normalization (min-max, z-score) |
| **Threshold calibration** | Genuine and impostor score distributions; choice of `T_low`, `T_high`, `T_final` with **nested k-fold** cross-validation |
| **Identification** *(additional experiment)* | Closed-set: **CMC** curve and rank-k accuracy; open-set: **DIR** at fixed FAR |
| **Anti-spoofing** | EER on ASVspoof; **APCER**, **BPCER** and **SFAR** on our replay and cloning attacks |
| **Content verification** | Whisper Word Error Rate (WER) on our recordings; answer and digit match accuracy after normalization; genuine users rejected because of transcription errors |
| **Anti-coercion** | Precision and recall of the stress flag (calm vs. simulated stress); alarm rate when every answer is wrong on purpose, false alarms of genuine users |
| **User behaviour** | **Doddington zoo** analysis: sheep, goats, lambs and wolves among our speakers |
| **Robustness** | Cross-device access, different microphones, background noise, cross-session recordings |

**Live attack tests shown in the demo:**

- **Replay**: playing a user's recording from a phone.
- **Cloned voice**: a TTS imitation of a team member.
- **Informed impostor**: right answers, wrong voice.

The interface has a **demo mode** for the admin, with a live analysis panel showing the text heard, the scores with their thresholds, the checks and the Mel spectrogram of every clip. The interface of a normal user never shows them. After each access it asks who was really speaking: these labels feed the FAR, FRR and EER computation.

<details>
<summary><b>📖 Glossary of metrics</b></summary>
<br/>

| Metric | Meaning |
| --- | --- |
| **FAR** | False Acceptance Rate: share of impostors wrongly accepted |
| **FRR** | False Rejection Rate: share of genuine users wrongly rejected |
| **EER** | Equal Error Rate: the operating point where FAR = FRR; the lower, the better |
| **ROC / DET** | Curves of the trade-off between the two errors as the threshold changes; DET uses a normal-deviate scale |
| **CMC** | Cumulative Match Characteristic: probability that the right identity is within the first *k* candidates |
| **DIR** | Detection and Identification Rate: open-set identification, the right identity found and accepted at a given FAR |
| **APCER** | Attack Presentation Classification Error Rate: share of attacks classified as genuine |
| **BPCER** | Bona fide Presentation Classification Error Rate: share of genuine samples classified as attacks |
| **SFAR** | Spoof False Acceptance Rate: share of spoofing attacks accepted by the whole verification system |
| **WER** | Word Error Rate of the speech recognizer |

</details>

---

## 🎓 Connection to the course

| Course topic | Where it appears in Sesame |
| --- | --- |
| **Performance evaluation** | FAR, FRR, EER, ROC and DET in verification; CMC and DIR in identification; nested k-fold for thresholds |
| **Anti-spoofing** | AASIST countermeasure, one-time digit challenge, APCER, BPCER and SFAR |
| **Multibiometric systems** | Score-level fusion of several samples (name, answers, digits), score normalization, voice combined with knowledge |
| **Recognition reliability** | Adaptive step-up: the less reliable the first score, the more evidence is requested |
| **Biometric failures** | Doddington zoo, variability of the voice across sessions, devices and health |
| **Template protection** | Encrypted templates, hashed answers, cancelable biometrics |

---

## 🔒 Privacy and ethics

> [!CAUTION]
> Voice is **biometric personal data** under GDPR art. 9: a password can be changed, a stolen voice cannot.
> - Every participant in our recordings signs a **written consent form**.
> - The **system** stores **no raw audio**: only encrypted embeddings and hashed answers.
> - The **experiment recordings** are kept in a **private** online bucket shared by the team, never in this repository, so experiments can be repeated and methods compared on the same data.
> - All models run **locally**. The online database is hosted in the **EU** and only receives encrypted embeddings and hashed answers.
> - All data is used only for this project and **deleted at the end** of it.

---

## 👥 Team

<div align="center">

<table>
  <tr>
    <td align="center" width="220">
      <a href="https://github.com/EdoConfo">
        <img src="https://images.weserv.nl/?url=github.com/EdoConfo.png&w=120&h=120&fit=cover&mask=circle&output=png" width="100" alt="Edoardo Conforti"/><br/>
        <b>Edoardo Conforti</b>
      </a><br/>
      <sub>@EdoConfo</sub>
    </td>
    <td align="center" width="220">
      <a href="https://github.com/LeleOrlandi02">
        <img src="https://images.weserv.nl/?url=github.com/LeleOrlandi02.png&w=120&h=120&fit=cover&mask=circle&output=png" width="100" alt="Emanuele Orlandi"/><br/>
        <b>Emanuele Orlandi</b>
      </a><br/>
      <sub>@LeleOrlandi02</sub>
    </td>
    <td align="center" width="220">
      <a href="https://github.com/TomTab17">
        <img src="https://images.weserv.nl/?url=github.com/TomTab17.png&w=120&h=120&fit=cover&mask=circle&output=png" width="100" alt="Tommaso Tabacchini"/><br/>
        <b>Tommaso Tabacchini</b>
      </a><br/>
      <sub>@TomTab17</sub>
    </td>
  </tr>
</table>

</div>

---

## 📚 References

- B. Desplanques, J. Thienpondt, K. Demuynck. *ECAPA-TDNN: Emphasized Channel Attention, Propagation and Aggregation in TDNN Based Speaker Verification.* Interspeech 2020.
- D. A. Reynolds, T. F. Quatieri, R. B. Dunn. *Speaker Verification Using Adapted Gaussian Mixture Models.* Digital Signal Processing, 2000.
- A. Radford et al. *Robust Speech Recognition via Large-Scale Weak Supervision.* ICML 2023.
- J. Jung et al. *AASIST: Audio Anti-Spoofing using Integrated Spectro-Temporal Graph Attention Networks.* ICASSP 2022.
- F. Eyben et al. *The Geneva Minimalistic Acoustic Parameter Set (GeMAPS) for Voice Research and Affective Computing.* IEEE Transactions on Affective Computing, 2016.
- A. Nagrani, J. S. Chung, A. Zisserman. *VoxCeleb: A Large-Scale Speaker Identification Dataset.* Interspeech 2017.
- N. K. Ratha, J. H. Connell, R. M. Bolle. *Enhancing Security and Privacy in Biometrics-Based Authentication Systems.* IBM Systems Journal, 2001.

**Tools:** [SpeechBrain](https://speechbrain.github.io/) · [ECAPA-TDNN on Hugging Face](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb) · [Whisper](https://github.com/openai/whisper) · [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [mlx-whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper) · [AASIST](https://github.com/clovaai/aasist) · [openSMILE](https://github.com/audeering/opensmile) · [Silero VAD](https://github.com/snakers4/silero-vad) · [ASVspoof](https://www.asvspoof.org/)

---

## 📄 License

Released under the [MIT License](LICENSE).

> [!NOTE]
> The licence covers **our code only**. Pre-trained models and datasets keep their own licences and terms of use (e.g. VoxCeleb and ASVspoof are for research use).

<div align="center">
<br/>
<sub>Built for the Biometric Systems course · Sapienza University of Rome</sub>
</div>
