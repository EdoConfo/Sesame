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
| Answers | `add_answer(enrollment_id, question_id, data, is_duress=False)` | Transcribes, normalizes and hashes the answer with a fresh salt, and encrypts the voice embedding of its clip |
| Finish | `finish(enrollment_id)` | Needs at least `speaker.enrollment_takes.min` takes and a regular answer to every question; builds the name voiceprint and the calm prosodic baseline, encrypts them and stores the `Profile` |
| Cancel | `cancel(enrollment_id)` | Drops an enrollment and everything it holds |

The constructor takes `pool_ids`, the ids of the question pool: a service cannot read the YAML
files, so `api/deps.py` builds the pool with `pool_from_dicts` and passes its ids. It also takes
an optional `clock`, `time.monotonic` by default, which tests replace to move time without
sleeping.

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

### Duress answer

The duress answer is an extra answer to one assigned question, given with `is_duress=True`. At
most one is accepted per enrollment, and it must differ from the regular answer to the same
question, which would otherwise raise the alarm at every genuine access. It does not replace the
regular answer: every question still needs one. Logs name the enrollment and the question of
each answer but never its kind, since the duress answer protects the user only while nobody else
knows it exists or which question carries it.

### Errors

Every error is an `EnrollmentError`: `InvalidNameError`, `InvalidLanguageError`,
`DuplicateNameError` (at `start`, or at `finish` if the same name was enrolled meanwhile),
`EnrollmentNotFoundError`, `InvalidClipError` and its subclasses `SilentClipError` and
`ClipTooShortError`, `TooManyTakesError`, `UnknownQuestionError`, `AnswerExistsError`,
`DuressAnswerExistsError`, `DuressMatchesAnswerError`, `EmptyAnswerError` and
`IncompleteEnrollmentError`. A rejected step changes nothing, so it can be retried.

`finish` takes the enrollment out of the ones in progress before building the voiceprint, so a
second call made meanwhile, such as a double submission, gets `EnrollmentNotFoundError` instead
of storing the profile twice or reporting a duplicate name. The enrollment is put back only if
the voiceprint cannot be built or the store fails, so that `finish` can be retried.

## Admin (`admin.py`)

`AdminService` lists and deletes users and changes the thresholds, demo mode and Whisper engine
in memory only; see the module docstring.
