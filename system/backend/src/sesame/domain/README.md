# Domain

Pure rules of the system, written with the Python standard library only. Nothing in this folder
imports a third-party library, a port, an adapter, a service or the API.

## Models

`models.py` defines the immutable data types shared by every port and service. Every model is a
frozen dataclass that checks its invariants when it is created and raises `ModelError` (a
`ValueError`) when they do not hold.

| Model | Holds | Checked on creation |
| --- | --- | --- |
| `AudioClip` | Mono PCM float32 samples as little-endian `bytes`, sampling rate in Hz | Rate > 0, whole samples; `from_floats` also rejects NaN and infinities |
| `Embedding` | A vector and the name of the model that produced it | Non-empty, finite, model named |
| `Word` | One recognized word with start and end time in seconds | Text present, 0 ≤ start ≤ end |
| `Transcript` | Recognized text, language, words with timings | Supported language, words in time order |
| `SpoofScore` | Probability that a clip is a live human voice | In [0, 1] |
| `StressScore` | Departure of the prosody from the calm baseline | In [0, 1] |
| `Question` | A question of the pool in English and Italian | Identifier and both texts present |
| `StoredAnswer` | Hash and salt of a normalized answer, optional encrypted embedding, duress flag | Identifier, hash, salt and ciphertext (if any) present |
| `Profile` | An enrolled user: keyed hash (HMAC) and encryption of the claimed name, encrypted templates, embedding model, stored answers | Fields present, supported language, at least one answer, no repeated question and kind |

`Language` is `"en"` or `"it"`; `Outcome` is `ACCEPT`, `REJECT` or `ALARM`.

Audio is stored as `bytes` rather than a tuple of floats because it is compact and is handed to
decoders and models without conversion; `AudioClip.from_floats` and `AudioClip.to_floats` convert.

The prosodic baseline is an `Embedding` with model `PROSODY_BASELINE_MODEL` (`"egemaps"`), so the
same cipher that protects the voiceprints protects it too.

The claimed name is never held in clear: a `Profile` keeps only its keyed hash, to find the
profile from a claim, and its encryption, to list users in the admin panel.

Fields holding name keys, hashes, salts or ciphertexts are left out of `repr`, so a model printed
in a log never exposes them.

## Questions

`questions.py` builds the pool of personal questions and assigns some of them to each user at
enrollment.

- `pool_from_dicts(en, it)` turns the parsed entries of `config/questions/en.yaml` and `it.yaml`
  into a list of `Question` models, in the order of the English file. Both files must hold the
  same ids, because profiles store question ids and a user must be asked the same question in
  either language.
- `assign(pool_ids, n, rng)` draws `n` distinct ids, uniformly and without repetition. In the
  running system `rng` is `random.SystemRandom()`, so the draw cannot be predicted; tests pass a
  seeded `random.Random` to make it reproducible.
- `QuestionPoolError` (a `ValueError`) is raised when the pool is empty, an entry lacks its id or
  text, an id is repeated, the two files hold different ids, an id or text is blank, or `n` is
  outside 1 to the pool size. A blank id or text is first caught by `Question` and re-raised as a
  `QuestionPoolError`, so callers handle a single error.

The module receives data already parsed rather than reading the YAML files itself: parsing YAML
needs a third-party library, which the domain may not import, so the caller outside the domain
reads the files and hands the entries over.

Choosing which assigned question carries the duress answer is left to the user and is not done
here.
