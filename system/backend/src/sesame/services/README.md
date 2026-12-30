# Services

Use cases of the system, built on the ports and the domain with the Python standard library only.
A service receives its adapters through its constructor and never imports an adapter or the API:
`api/deps.py` builds the adapters from the configuration and hands them over.

## Enrollment (`enrollment.py`)

`EnrollmentService` enrolls a user in steps, one request each, keeping the enrollments in progress
in memory:

| Step | Method | What it does |
| --- | --- | --- |
| Start | `start(name, language)` | Normalizes the name with `normalize_name`, rejects it if a profile already has its name key, and assigns `questions.assigned_per_user` questions with `questions.assign(pool_ids, n, rng)` |
| Name takes | `add_name_take(enrollment_id, data)` | Adds one recording of the name, up to `speaker.enrollment_takes.max` |
| Answers | `add_answer(enrollment_id, question_id, data)` | Transcribes, normalizes and hashes the answer with a fresh salt, and encrypts the voice embedding of its clip |
| Replace a take | `replace_name_take(enrollment_id, take, data)` | Records again a name take already sent, `take` counted from 1; the number of takes does not change |
| Replace an answer | `replace_answer(enrollment_id, question_id, data)` | Records again an answer already sent, hashed with a fresh salt |
| Finish | `finish(enrollment_id)` | Needs at least `speaker.enrollment_takes.min` takes and an answer to every question; builds the name voiceprint and the calm prosodic baseline, encrypts them and stores the `Profile` |
| Cancel | `cancel(enrollment_id)` | Drops an enrollment and everything it holds |

The constructor takes `pool_ids`, the ids of the question pool: a service cannot read the YAML
files, so `api/deps.py` builds the pool with `pool_from_dicts` and passes its ids. It also takes
an optional `clock`, `time.monotonic` by default, which tests replace to move time without
sleeping.

### Replacing a recording

A take or an answer can be recorded again as long as the enrollment is in progress. The new clip
goes through the same checks as the first one and is swapped in only once accepted, so a rejected
clip leaves the old one in place. The swap drops everything that came from the old clip: its
audio or its hash and voice embedding, and its prosodic features, which no longer count in the
baseline. A take or an answer never sent cannot be replaced (`TakeNotFoundError`,
`AnswerNotFoundError`).

The clip is analysed without holding the lock, so the enrollment is looked up again before the
swap: if it finished, was cancelled or expired meanwhile, the replacement raises
`EnrollmentNotFoundError` and changes nothing. If two requests replace the same recording at
once, the last one accepted stays.

### Expiry

An enrollment in progress expires `enrollment.ttl_s` seconds after `start`, whatever steps were
taken meanwhile. Expired enrollments are dropped, with their name takes, at the next request to
the service, whichever enrollment it is for, and from then on behave as if they never existed:
every step on them raises `EnrollmentNotFoundError`. Expiry is checked at each request rather
than by a timer, because the service has no thread of its own.

### Clips

Every upload is decoded at `audio.sample_rate_hz`, rejected if longer than `audio.max_clip_s`,
and rejected if it holds no speech (`SilentClipError`) or less than `audio.min_speech_s` of
speech (`ClipTooShortError`). Speech is measured on the segments found by the voice activity
detector, not on the trimmed clip, whose silence margins would make it look longer. The trimmed
clip is what the models receive.

### What is kept

- **Name**: only its keyed hash (`NameKeyer`) and its encryption (`NameCipher`), computed at
  `start`; the name itself is not kept. The same `normalize_name` is used by verification, so a
  claim finds the profile.
- **Answers**: hashed as soon as they are transcribed; the transcript is not kept and never
  logged.
- **Audio**: each clip is reduced at once to its prosodic features and, for answers, its voice
  embedding. Only the trimmed name takes stay in memory, because the speaker encoder needs them
  all together; they are dropped when the enrollment finishes, is cancelled or expires.
- **Prosodic baseline**: the per-feature mean of the features of every accepted clip, stored as an
  `Embedding` with model `PROSODY_BASELINE_MODEL`. An `Embedding` has no feature names, so its
  values follow the sorted feature names: verification rebuilds the mapping from
  `sorted(stress.features(clip))` in the same order.

### Errors

Every error is an `EnrollmentError`: `InvalidNameError`, `InvalidLanguageError`,
`DuplicateNameError` (at `start`, or at `finish` if the same name was enrolled meanwhile),
`EnrollmentNotFoundError`, `InvalidClipError` and its subclasses `SilentClipError` and
`ClipTooShortError`, `TooManyTakesError`, `TakeNotFoundError`, `UnknownQuestionError`,
`AnswerExistsError`, `AnswerNotFoundError`, `EmptyAnswerError` and `IncompleteEnrollmentError`.
A rejected step changes nothing, so it can be retried.

`finish` takes the enrollment out of the ones in progress before building the voiceprint, so a
second call made meanwhile, such as a double submission, gets `EnrollmentNotFoundError` instead
of storing the profile twice or reporting a duplicate name. The enrollment is put back only if
the voiceprint cannot be built or the store fails, so that `finish` can be retried.

### Analysis

In demo mode the four steps that receive a clip return its analysis; see
[Analysis of a clip](#analysis-of-a-clip-analysispy).

## Verification (`verification.py`)

`VerificationService` runs a verification step by step and decides only at the end; see the module
docstring for the steps.

### Coercion

Nothing is set up at enrollment to signal coercion: under threat the user answers every question
wrongly on purpose. When the voice matches and no answer to the user's assigned questions is
right, the decision is the silent alarm, which looks like an acceptance. Answers to decoys are
ignored, and an answer given after its time limit counts as wrong. An impostor who knows no answer
is rejected, because the voice is checked first.

At least `questions.min_asked` real questions are asked, and their number depends only on the
voice score on the name, never on the answers. No step tells whether an answer was right. In demo
mode the details of the result report the signal as `duress`.

## Analysis of a clip (`analysis.py`)

With demo mode on, every step that receives a clip returns a `ClipAnalysis`: what the system heard
and measured on that clip, each score with its threshold. With demo mode off it returns None and
the replies do not change. The analysis only copies what the step has already computed; the rest
is None:

| Step | Filled |
| --- | --- |
| Enrollment, name take | Nothing: the take is not transcribed or scored |
| Enrollment, answer | `heard` |
| Verification, name | `heard`, `voice` with `t_low`, `t_high` and `t_voice`, `spoof` and `stress` with their thresholds |
| Verification, answer | `heard`, `voice` with `t_voice`, `spoof` and `stress` with their thresholds, `answer_ok` |
| Verification, digits | `heard`, `voice` with `t_voice`, `spoof` and `stress` with their thresholds, `digits_ok` |

- **When it is given.** The services receive `demo_mode`, a function that reads the present value,
  and call it when the reply is built, after the clip is processed. Each clip stands alone: if the
  admin changes demo mode during a session, the next reply follows the new value, a clip being
  processed when it is turned off gets no analysis, and earlier clips are never given back. The
  decision, the questions asked and the time limits do not depend on it.
- **Voice.** `voice` is the raw score of the clip. The final decision normalizes the scores and
  compares their mean with `t_voice`, so the session value exists only in the details of the
  result. It is None for a name that is not enrolled.
- **Decoys.** An answer to a decoy is never scored for voice, so `voice` is None for every answer
  that is not right: a wrong answer to a real question and an answer to a decoy look the same.
- **Text heard.** It is personal data: it is only returned, never stored in a session or an
  enrollment, never logged and left out of the `repr` of the objects that hold it. The expected
  answers and digits are never part of the analysis.

## Admin (`admin.py`)

`AdminService` lists and deletes users and changes the thresholds, demo mode and Whisper engine
in memory only; see the module docstring.
