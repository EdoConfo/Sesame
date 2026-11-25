<div align="center">

# 🎙️ Sesame

### Voice biometric verification resistant to spoofing and coercion

*Say your name. Answer three questions. Your voice is the key.*

<br/>

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![PyTorch](https://img.shields.io/badge/PyTorch-EE4C2C?logo=pytorch&logoColor=white)
![SpeechBrain](https://img.shields.io/badge/SpeechBrain-ECAPA--TDNN-4B8BBE)
![Whisper](https://img.shields.io/badge/Whisper-ASR-412991)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Windows-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

**Biometric Systems**<br/>
MSc in Computer Science<br/>
Sapienza University of Rome<br/>
Prof. Maria De Marsico<br/>
A.Y. 2026/2027

</div>

---

## 📖 Table of contents

- [Overview](#-overview)
- [How it works](#-how-it-works)
- [Pipeline architecture](#-pipeline-architecture)
- [Decision logic](#-decision-logic)
- [Threat model](#-threat-model)
- [Technologies and models](#-technologies-and-models)
- [Datasets](#-datasets)
- [Evaluation](#-evaluation)
- [Privacy and ethics](#-privacy-and-ethics)
- [Team](#-team)
- [References](#-references)
- [License](#-license)

---

## 🔍 Overview

**Sesame** is a voice-based biometric verification system. To get access, a user:

1. says their **name and surname** (identity claim);
2. answers **3 questions drawn at random** from a personal pool they answered at enrollment.

The system checks **who** is speaking (voice traits: timbre, pitch, intonation, pronunciation), **what** they say (the answers must match), whether the voice is **live and human**, and whether the speaker may be **under threat**.

> [!IMPORTANT]
> Sesame is designed to stop three kinds of forced access:
> - **Replay attacks**: playing back a recording of the victim.
> - **Synthetic voices**: text-to-speech and voice cloning (deepfakes).
> - **Coercion**: the real user forced to authenticate under threat.

Voice and knowledge are verified **in the same gesture**: knowing the answers is not enough without the right voice, and the right voice is not enough without the right answers.

---

## ⚙️ How it works

The system has two phases: **enrollment** (once per user) and **verification** (at every access).

### 1 · Enrollment

```mermaid
flowchart LR
    A(["👤 New user"]) --> B["Says name + surname<br/>3–5 times"]
    B --> C["Answers the personal<br/>question pool by voice"]
    C --> D["Pre-processing<br/>normalization · VAD"]
    D --> E1["ECAPA-TDNN<br/>voice embeddings"]
    D --> E2["Whisper<br/>answer transcripts"]
    D --> E3["openSMILE<br/>calm prosodic profile"]
    E1 --> F[("🔐 User profile<br/>SQLite")]
    E2 --> F
    E3 --> F
    G["Optional:<br/>duress answer"] -.-> F
```

The stored profile contains:

| Item | What it is | Used for |
| --- | --- | --- |
| **Voice template** | Average speaker embedding of all enrollment clips | Speaker verification |
| **Expected answers** | Normalized text of each answer, stored encrypted | Content verification |
| **Prosodic baseline** | Pitch, speaking rate, energy, pauses in calm conditions | Stress detection |
| **Duress answer** *(optional)* | An alternative answer agreed in advance | Silent alarm under coercion |

### 2 · Verification

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant S as Sesame
    U->>S: Says name + surname
    S->>S: Load claimed user profile
    loop 3 random questions
        S->>U: Show question (with time limit)
        U->>S: Spoken answer
        S->>S: Run the 4 checks on the clip
    end
    S->>S: Fuse scores across the 4 clips
    S-->>U: Accept · Reject · Accept + silent alarm
```

Every clip (name + 3 answers) goes through **four checks in parallel**:

```mermaid
flowchart TD
    A["🎧 Audio clip"] --> P["Pre-processing<br/>16 kHz mono · normalization · VAD"]
    P --> Q1["🗣️ Who is speaking?<br/><b>Speaker verification</b><br/>ECAPA-TDNN · cosine similarity"]
    P --> Q2["📝 What is being said?<br/><b>Content verification</b><br/>Whisper · fuzzy matching"]
    P --> Q3["🛡️ Is it a live human voice?<br/><b>Anti-spoofing</b><br/>AASIST"]
    P --> Q4["⚠️ Is the speaker under stress?<br/><b>Anti-coercion</b><br/>openSMILE eGeMAPS"]
    Q1 --> F{{"⚖️ Score fusion<br/>and decision"}}
    Q2 --> F
    Q3 --> F
    Q4 --> F
```

---

## 🧩 Pipeline architecture

| Module | Task | Technique | Output |
| --- | --- | --- | --- |
| **Acquisition** | Record audio from the microphone | 16 kHz, mono | Audio clip |
| **Pre-processing** | Clean the signal | Normalization, noise reduction, Silero VAD | Clean speech |
| **ASR** | Understand *what* is said | Whisper (faster-whisper) | Text + timestamps |
| **Answer check** | Is the answer correct? | Text normalization + fuzzy matching (rapidfuzz) | Match / no match |
| **Speaker verification** | Is it the same person? | ECAPA-TDNN embeddings + cosine similarity; baseline MFCC + GMM-UBM | Identity score |
| **Anti-spoofing** | Live voice or replay / synthetic? | AASIST trained on ASVspoof | Bona fide score |
| **Anti-coercion** | Is the speaker forced? | eGeMAPS prosodic features vs. calm baseline + duress answer | Duress flag |
| **Fusion** | Final decision | Hard gates, then threshold on the mean identity score | Accept / Reject / Alarm |

---

## ⚖️ Decision logic

Content and liveness act as **hard gates**: a single wrong answer or a single spoofed clip rejects the attempt. Only then is the identity score compared with the threshold.

```mermaid
flowchart TD
    S(["4 scored clips"]) --> G1{"All answers<br/>correct?"}
    G1 -- No --> R(["❌ Reject"])
    G1 -- Yes --> G2{"All clips<br/>bona fide?"}
    G2 -- No --> R
    G2 -- Yes --> G3{"Mean identity score<br/>≥ threshold?"}
    G3 -- No --> R
    G3 -- Yes --> G4{"Duress answer given<br/>or stress detected?"}
    G4 -- Yes --> AL(["🚨 Accept + silent alarm"])
    G4 -- No --> AC(["✅ Accept"])
```

> [!NOTE]
> The identity threshold is chosen on development data, either at the **Equal Error Rate** (EER) point or at a target **False Acceptance Rate** (FAR).

---

## 🛡️ Threat model

| Attack | Example | Countermeasure |
| --- | --- | --- |
| **Replay** | Recording of the victim saying their name | **Random questions**: an old recording is unlikely to contain the right answers in the right order. Anti-spoofing detects replay traces (loudspeaker, room echo). |
| **Synthetic voice** | TTS or voice cloning trained on the victim's audio | Anti-spoofing model trained on ASVspoof LA. **Answer time limit** makes generating audio on the fly hard. |
| **Impostor** | Someone imitating the victim's voice | Speaker verification with a threshold set on EER or target FAR. |
| **Knowledge theft** | Attacker knows the victim's answers | Not enough: the voice must match too. |
| **Coercion** | Victim forced to authenticate under threat | **Duress answer** grants apparent access and raises a silent alarm. Prosodic stress detection as a supporting signal. |

> [!WARNING]
> **Stress detection from voice is an open research problem.** Anxiety, a cold or a noisy room also change the voice. For this reason the **duress answer is the primary defence** against coercion, and prosodic analysis is evaluated separately as a supporting signal only.

---

## 🧠 Technologies and models

| Area | Tools |
| --- | --- |
| Language | Python |
| Deep learning | PyTorch, torchaudio |
| Audio and features | librosa, openSMILE, Silero VAD |
| Speaker verification | SpeechBrain (ECAPA-TDNN), scikit-learn (GMM-UBM baseline) |
| Speech recognition | Whisper via faster-whisper |
| Anti-spoofing | AASIST |
| Text matching | rapidfuzz |
| Demo | Gradio / Streamlit |
| Storage | SQLite (answers encrypted) |
| Evaluation | NumPy, scikit-learn, Matplotlib |

<details>
<summary><b>🗣️ ECAPA-TDNN — speaker verification</b></summary>
<br/>

**ECAPA-TDNN** (*Emphasized Channel Attention, Propagation and Aggregation in Time Delay Neural Network*) is a neural network that turns a speech clip of any length into a fixed-size vector, the **speaker embedding**, that captures *who* is speaking regardless of *what* they say.

- Built on a TDNN (1D convolutions over time) with **Squeeze-and-Excitation** blocks that weigh the most informative channels.
- **Multi-layer feature aggregation** combines shallow and deep features.
- **Attentive statistics pooling** focuses on the frames that matter most for identity.
- We use the SpeechBrain model pre-trained on **VoxCeleb**, which outputs 192-dimensional embeddings.

Two clips are compared with **cosine similarity**: the closer to 1, the more likely they come from the same speaker.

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

**Whisper** is an open-source (MIT licence) **speech-to-text** model by OpenAI: an encoder-decoder Transformer trained on about 680,000 hours of multilingual audio. It runs **locally**: no audio leaves the machine.

> [!NOTE]
> Whisper understands **what** is said, not **who** says it. It does not identify the speaker: that is the job of ECAPA-TDNN.

In Sesame, Whisper:

- **transcribes the answers**, so they can be compared with the expected ones;
- makes the **random questions** an effective defence against replay: without content checks, any recording of the victim would pass;
- recognizes the **duress answer**;
- provides **word timestamps**, useful to measure pauses and speaking rate for stress analysis.

We use **faster-whisper**, a re-implementation on the CTranslate2 engine that is faster and lighter on CPU with the same accuracy.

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
<summary><b>✂️ Silero VAD and rapidfuzz — support tools</b></summary>
<br/>

- **Silero VAD** (*Voice Activity Detection*) finds the parts of the clip that contain speech and cuts silence and background noise before every other module.
- **rapidfuzz** computes fuzzy string similarity (Levenshtein-based), so that small transcription errors ("Fido" vs. "Fydo") do not reject a correct answer.

</details>

---

## 🗂️ Datasets

| Use | Dataset | Notes |
| --- | --- | --- |
| Speaker verification | **VoxCeleb1** (test set) | Standard benchmark for EER |
| Anti-spoofing | **ASVspoof 2019** (LA and PA), **ASVspoof 5** | LA = synthetic speech, PA = replay |
| Stress and emotion | **RAVDESS**, **CREMA-D** | Acted emotions, not real threat: a stated limitation |
| **Our own dataset** | Recordings of the team and volunteers | Real questions and answers, multiple sessions on different days, replay attacks recorded by us |

---

## 📈 Evaluation

| What | Metrics |
| --- | --- |
| **Speaker verification** | FAR, FRR, **EER**, ROC and DET curves; ECAPA-TDNN vs. GMM-UBM |
| **Effect of random questions** | EER with name + surname only vs. name + surname + 3 answers |
| **Anti-spoofing** | EER on ASVspoof; share of replay and synthetic attacks blocked on our dataset |
| **Content verification** | Whisper Word Error Rate (WER) on our recordings; answer-match accuracy |
| **Anti-coercion** | Precision and recall of the stress flag (calm vs. simulated stress); duress answer reliability |
| **Robustness** | Different microphones, background noise, cross-session recordings |

> [!TIP]
> **Glossary.** **FAR**: share of impostors wrongly accepted. **FRR**: share of genuine users wrongly rejected. **EER**: the operating point where FAR = FRR; the lower, the better.

---

## 🔒 Privacy and ethics

> [!CAUTION]
> Voice is **biometric personal data** under the GDPR.
> - Every participant in our dataset signs a **written consent form**.
> - Recordings, voice templates and user databases are **never committed** to this repository.
> - Data is used only for this project and **deleted at the end** of it.
> - Expected answers are stored **encrypted**.

---

## 👥 Team

<div align="center">

<table>
  <tr>
    <td align="center" width="180">
      <a href="https://github.com/EdoConfo">
        <img src="https://images.weserv.nl/?url=github.com/EdoConfo.png&w=120&h=120&fit=cover&mask=circle&output=png" width="100" alt="Edoardo Conforti"/><br/>
        <b>Edoardo Conforti</b>
      </a><br/>
      <sub>@EdoConfo</sub>
    </td>
    <td align="center" width="180">
      <a href="https://github.com/LeleOrlandi02">
        <img src="https://images.weserv.nl/?url=github.com/LeleOrlandi02.png&w=120&h=120&fit=cover&mask=circle&output=png" width="100" alt="Emanuele Orlandi"/><br/>
        <b>Emanuele Orlandi</b>
      </a><br/>
      <sub>@LeleOrlandi02</sub>
    </td>
    <td align="center" width="180">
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

**Tools:** [SpeechBrain](https://speechbrain.github.io/) · [ECAPA-TDNN on Hugging Face](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb) · [Whisper](https://github.com/openai/whisper) · [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [AASIST](https://github.com/clovaai/aasist) · [openSMILE](https://github.com/audeering/opensmile) · [Silero VAD](https://github.com/snakers4/silero-vad) · [ASVspoof](https://www.asvspoof.org/)

---

## 📄 License

Released under the [MIT License](LICENSE).

> [!NOTE]
> The licence covers **our code only**. Pre-trained models and datasets keep their own licences and terms of use (e.g. VoxCeleb and ASVspoof are for research use).

<div align="center">
<br/>
<sub>Built for the Biometric Systems course · Sapienza University of Rome</sub>
</div>
