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
| `StoredAnswer` | Hash and salt of a normalized answer, optional encrypted embedding | Identifier, hash, salt and ciphertext (if any) present |
| `Profile` | An enrolled user: keyed hash (HMAC) and encryption of the claimed name, encrypted templates, embedding model, stored answers | Fields present, supported language, at least one answer, no repeated question |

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

## Decision

`decision.py` fuses the normalized scores of a verification and takes the final decision, once,
at the end. `decide(evidence, weights, t_final, t_voice, spoof_threshold, stress_threshold)`
applies these rules in order:

1. wrong digits, or a spoof probability above `spoof_threshold`: `REJECT`;
2. voice score below `t_voice`: `REJECT`;
3. every answer to the user's assigned questions wrong, decoys ignored: `ALARM`;
4. fused identity score below `t_final`: `REJECT`;
5. stress above `stress_threshold`: `ALARM`;
6. otherwise: `ACCEPT`.

The fused score is the weighted sum of the voice score, the share of right answers and the digit
check (`fuse`). Rule 2 checks the voice on its own before the fusion: in the weighted sum, right
answers and digits can carry a weak voice, so someone who stole the answers could otherwise pass
with a voice that is only vaguely similar.

Rule 3 (`coercion_signalled`) is how a user signals coercion: by answering every question wrongly
on purpose. With a matching voice this is very unlikely for the real user acting freely, and a
wrong answer sounds like any other to a coercer. It comes after the voice check, so an impostor
who knows no answer is rejected, and before the fusion, so a coerced user always seems to get in.
One right answer is enough to leave the decision to the fused score. The rule needs at least two
questions, or one forgotten answer would raise the alarm: `questions.min_asked` is 2, and the
number of questions never depends on the answers.

`ALARM` is returned exactly like `ACCEPT`, with no reason attached, so that the alarm stays
silent. `DecisionError` (a `ValueError`) is raised when a score, a weight or a threshold is
outside [0, 1], the weights do not sum to 1, or the answer counts are impossible.
