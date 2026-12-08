# Experiments

Evaluation scripts of Sesame and their tests. They read only `system/backend` and the data folder
(`SESAME_DATA_DIR`), and write only here and in `assets/generated/`.

| File | Purpose |
| --- | --- |
| `metrics.py` | FAR, FRR, EER, ROC, DET, CMC, DIR and anti-spoofing metrics |
| `latex_export.py` | Numbers and tables as LaTeX macros for the report and the slides |
| `record.py` | Recording sessions of the data collection |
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

### Interruptions and failed uploads

Takes already saved in the session folder are skipped, so an interrupted session is resumed by
running the same command again. A failed upload keeps the clip locally and the tool ends with
the list of files not uploaded; send them with the same command and `--upload-only`.
