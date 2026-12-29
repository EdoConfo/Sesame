# Experiments

Evaluation scripts of Sesame and their tests. They read only `system/backend` and the data folder
(`SESAME_DATA_DIR`), and write only here and in `assets/generated/`.

| File | Purpose |
| --- | --- |
| `metrics.py` | FAR, FRR, EER, ROC, DET, CMC, DIR and anti-spoofing metrics |
| `latex_export.py` | Numbers and tables as LaTeX macros for the report and the slides |
| `record.py` | Recording sessions of the data collection |
| `train_ubm.py` | Universal background model of the GMM-UBM speaker encoder |
| `asvspoof.py` | AASIST anti-spoofing evaluation on ASVspoof 2019 LA |
| `tests/` | Tests, run with the backend suite (`uv run pytest` from `system/backend/`) |

## Recording tool

`record.py` guides one session of the [recording protocol](../../docs/recording_protocol.md). It
shows each phrase, records it in mono at `audio.sample_rate_hz` (16 kHz), plays it back and asks
whether to keep it, record it again or play it again. Each take is stopped with Enter, or by its
time limit: `audio.max_clip_s` for names and answers, `challenge.timeout_s` for digit strings
(with a countdown), and 5 seconds for the stress takes. A warning is shown when a take clips.

Kept takes are saved as FLAC in `<data_dir>/recordings/<participant_code>/<session>/` and
uploaded to the same path in the private `recordings` bucket. The tool needs the
`experiments` extra (`sounddevice`, `soundfile`) and, for uploads, `SUPABASE_URL` and
`SUPABASE_SERVICE_ROLE_KEY` in `.env`. Clips never go into the repository.

Each kept digits clip also has a text file with the same name (`digits_01.txt` for
`digits_01.flac`) holding exactly the digits shown, separated by spaces, e.g. `4 8 1 9 2 6`. The
evaluation compares the transcripts with it. Text files are never uploaded, not even with
`--upload-only`: they stay only on the computer that recorded the session, in its session folder,
so do not delete that folder after the upload.

### Before starting

1. Check the signed consent form (`docs/consent_form.md`): the tool refuses to start without
   `--consent-confirmed`.
2. Use the anonymous participant code (`P01` ... `P20`), never a name: other codes are refused.
3. Turn off the audio enhancements of the operating system and check the level.

### Running a session

From `system/backend/`:

```bash
uv run --env-file ../../.env python ../experiments/record.py --participant P01 --session s1 --language en --questions q03,q11,q17,q24,q40 --duress-question q17 --consent-confirmed
```

| Option | Meaning |
| --- | --- |
| `--participant` | Anonymous code, `P` followed by two digits |
| `--session` | `s1` or `s2` |
| `--consent-confirmed` | The signed consent form was checked |
| `--questions` | The 5 assigned question ids of the pool, comma separated |
| `--duress-question` | One of them, whose duress answer is recorded |
| `--language` | `en` or `it`; default `asr.language` |
| `--skip-stress` | Leave out the optional stress takes of `s2` |
| `--no-upload` | Keep the clips only locally |
| `--upload-only` | Upload the clips already saved for this session, record nothing |

The takes follow the protocol:

| Take | `s1` | `s2` | File |
| --- | --- | --- | --- |
| Name and surname | 5 | 3 | `name_01.flac` |
| Calm answer, per question | 2 | 1 | `<question_id>_calm_01.flac` |
| Duress answer | 1 | 1 | `<question_id>_duress_01.flac` |
| Stress answer, first 2 questions | – | 1 | `<question_id>_stress_01.flac` |
| Random digit string | 5 | 5 | `digits_01.flac` |

Question ids already start with `q` (`q03`), so the files are named `q03_calm_01.flac`.

### Failed takes

Each take is recorded in a child process, which ends without stopping the audio stream: on macOS
stopping it can deadlock inside the audio libraries. `Recording` is shown only when the microphone
is open, so wait for it before speaking. If the microphone does not open, or does not answer within
5 seconds after the stop, the tool ends that process, shows `Recording failed, record this take
again` with the reason and offers the same take. The clips already kept are not touched.

If every attempt fails, check that the terminal may use the microphone in the privacy settings of
the operating system and that an input device is connected.

### Interruptions and failed uploads

Takes already saved in the session folder are skipped, so an interrupted session is resumed by
running the same command again. Their digits are kept too, while a digits clip that was deleted
and is recorded again gets new digits in its text file. A failed upload keeps the clip locally and the tool ends with
the list of files not uploaded; send them with the same command and `--upload-only`.

## UBM training

`train_ubm.py` trains the universal background model (UBM) used by the MFCC + GMM-UBM speaker
encoder (`sesame/adapters/speaker/gmm_ubm.py`): a diagonal-covariance Gaussian mixture fitted by
EM on the MFCC frames of many speakers (Reynolds, Quatieri and Dunn, 2000).

It trains only on the bona fide clips of ASVspoof 2019 LA, as listed by the countermeasure
protocols, from `<data_dir>/datasets/asvspoof2019-la/`. Download them first with
`scripts/download_datasets.py --only asvspoof2019-la`. Spoofed clips are never read, and neither
is `<data_dir>/recordings/`, so none of our volunteers is in the UBM. Frames come from the
encoder's own `extract_features`, at the sample rate of `audio.sample_rate_hz`. Each clip gives
at most its share of `--max-frames`, picked at random, so every speaker is represented and memory
stays bounded. Clips too short for the delta window are skipped.

From `system/backend/`:

```bash
uv run python ../experiments/train_ubm.py
uv run python ../experiments/train_ubm.py --components 256 --partitions train
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--partitions` | `train dev` | ASVspoof 2019 LA partitions used (`train`, `dev`, `eval`) |
| `--components` | 512 | Gaussians in the mixture |
| `--max-frames` | 1000000 | Upper bound on the training frames, spread evenly over the clips |
| `--max-iterations` | 100 | Upper bound on the EM iterations |
| `--seed` | 0 | Seed of the frame choice and of the initialization |
| `--n-mfcc` | 19 | Cepstral coefficients per frame, without the zeroth (energy) |
| `--n-mels` | 40 | Filters of the mel filter bank |
| `--frame-s` | 0.025 | Length of an analysis frame, in seconds |
| `--hop-s` | 0.01 | Step between two frames, in seconds |
| `--delta-width` | 9 | Frames over which the deltas are computed, odd and at least 3 |
| `--overwrite` | off | Replace an existing UBM |

The UBM is saved with its MFCC settings to `<models_dir>/ubm/ubm.npz`, where the encoder reads
it, and the script prints the training time and the file size. It refuses to replace an existing
UBM without `--overwrite`: voiceprints are only comparable on the same UBM, so after retraining
every user must enroll again.

## ASVspoof evaluation

`asvspoof.py` evaluates the AASIST spoof detector of the system
(`sesame/adapters/antispoof/aasist.py`) on the evaluation partition of ASVspoof 2019 LA, the
benchmark of the published weights (Jung et al., ICASSP 2022). Every clip listed by the
countermeasure protocol is scored exactly as a verification would score it: the bona fide
probability averaged over consecutive 4 s windows. From these scores it computes:

- the pooled equal error rate (EER) and its threshold, compared with the published EER;
- APCER and BPCER (ISO/IEC 30107-3) at the configured threshold `antispoof.threshold` and at
  the EER threshold;
- the EER and the APCER against each attack, A07 to A19, and the worst attack.

Download the dataset and the weights first:

```bash
uv run --project system/backend python scripts/download_datasets.py --only asvspoof2019-la
uv run --project system/backend python scripts/download_models.py --only aasist
```

Then, from `system/backend/`:

```bash
uv run python ../experiments/asvspoof.py
uv run python ../experiments/asvspoof.py --limit 300
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--limit` | 0 | Score only the first N trials, as a quick check; nothing is exported (0: all) |
| `--rescore` | off | Ignore the cached scores and score every clip again |

The full run scores about 71000 clips on the CPU and takes a few hours. Scores are appended to
`runs/asvspoof/scores_eval.tsv` (ignored by git) as they are computed, so an interrupted run
resumes where it stopped. The outputs are:

| File | Content |
| --- | --- |
| `assets/generated/figures/asvspoof/det.pdf` | DET curve with the EER and the configured threshold |
| `assets/generated/figures/asvspoof/scores.pdf` | Score distributions of bona fide and spoofed clips |
| `assets/generated/figures/asvspoof/attacks.pdf` | EER and APCER against each attack |
| `assets/generated/results/asvspoof.tex` | Macros `\asvspoof...` (rates in percent) and the tables `\asvspoofAttackTable` and `\asvspoofComparisonTable` |

Only utterance identifiers, attack labels and scores are written: no audio and nothing about
the speakers.

The published EER scores only the first 4 s of each clip, while the system averages all the
windows of a clip and fills the last one by repeating its short tail. That repeated tail looks
artificial to the model, so the EER measured here (`\asvspoofEer`) is clearly above the
published one (`\asvspoofPublishedEer`); on a sample of the clips, scoring only the first 4 s
brings it back in line with the paper. The adapter is fixed in #178; run the script again with
`--rescore` afterwards.
