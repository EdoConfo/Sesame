# Prosody adapters

Implementations of the port in `sesame/ports/prosody.py`:

| Port | What it does |
| --- | --- |
| `StressDetector` | Extracts prosodic features of a clip and scores how far they depart from the user's calm baseline, in [0, 1] |

## Fake (`fake.py`) — tests only

`FakeStressDetector` lets the services and the API run offline, with no model.

- `features(clip)` returns two features: `rms_energy`, the root mean square of the samples,
  and `zero_crossing_rate`, the share of consecutive sample pairs that change sign, both in
  [0, 1]. They stand in for loudness and pitch.
- `score(clip, baseline)` is the mean over the two features of
  `|value - reference| / (|value| + |reference|)`, so it is 0 when the clip matches the
  baseline and grows towards 1 as it departs from it, whatever the scale of each feature.
- Without a baseline the clip is judged calm (score 0), so tests that do not care about
  stress never raise the silent alarm.
- An empty clip or a clip of digital silence raises `StressDetectorError`; any other clip,
  down to a single sample, is analysed.
- A baseline whose names are not exactly the two features above, or with a value that is not
  finite, raises `StressDetectorError`.

It is deterministic and uses no randomness. **It detects no stress**: real voices always go
through the real adapters.

## eGeMAPS (`egemaps.py`)

`EgemapsStressDetector` uses openSMILE with the eGeMAPSv02 feature set (Eyben et al., *The
Geneva Minimalistic Acoustic Parameter Set (GeMAPS) for Voice Research and Affective
Computing*, IEEE Transactions on Affective Computing, 2016). openSMILE ships its own binary for
macOS, Windows and Linux and needs no downloaded model; it is imported only when the detector
is built.

- `features(clip)` returns the 88 eGeMAPSv02 functionals under their openSMILE names, for a
  clip at any sample rate. The enrollment service averages them over the calm clips to build
  the baseline, so the whole set is kept: later experiments can choose other features without
  re-enrolling anyone.
- `score(clip, baseline)` compares only five of them with the baseline:

  | Feature | eGeMAPS functional | Why |
  | --- | --- | --- |
  | Pitch | `F0semitoneFrom27.5Hz_sma3nz_amean` | Mean F0 rises under stress and arousal, the most consistent vocal marker of stress |
  | Jitter | `jitterLocal_sma3nz_amean` | Cycle-to-cycle pitch perturbation changes with tension of the vocal folds |
  | Shimmer | `shimmerLocaldB_sma3nz_amean` | Cycle-to-cycle amplitude perturbation, the same effect on loudness |
  | Loudness | `loudness_sma3_amean` | Vocal effort changes under stress, louder or more subdued |
  | Speech rate | `loudnessPeaksPerSec` | The pseudo-syllable rate of eGeMAPS: stressed speakers speed up or hesitate |

  Each is put on a scale that starts from a true zero (pitch is converted from semitones above
  27.5 Hz to Hz; 0, meaning nothing was voiced, stays 0), and the score is the mean over the
  five of `|value - reference| / (|value| + |reference|)`: 0 when the clip matches the
  baseline, towards 1 as it departs from it, with no constant to tune. The alarm threshold,
  `prosody.stress_threshold`, is calibrated by the experiments.
- Without a baseline the clip is judged calm (score 0): there is no calm voice of this user to
  compare with, judging against other people's voices would flag every naturally high or loud
  voice, and stress is only a supporting signal, the primary defence being to answer every
  question wrongly on purpose.
- An empty clip, digital silence, or a clip too short for openSMILE (under about a tenth of a
  second, where it returns NaN) raises `StressDetectorError`; so does a baseline with other
  names than the 88 functionals or a value that is not finite.

It is deterministic and its tests, contract suite included, run by default, since no weights
are needed.

## Contract suite

Every adapter here must pass the contract suite in `tests/contracts/test_stress_detector.py`.
To run it against a new adapter, subclass the contract class in `tests/adapters/prosody/`
and override `make_adapter`, as `tests/adapters/prosody/test_fake.py` does for the fake:

```python
class TestMyDetector(StressDetectorContract):
    def make_adapter(self) -> StressDetector:
        return MyDetector()
```

Synthetic tones and noise are neither calm nor stressed voices, so the suite never checks how
stressed a clip is judged: it checks that the detector is named, that every clip gets the same
feature names with finite values, that features and scores are repeatable, that every score is
in [0, 1] with no baseline, with the features of another clip and with an averaged baseline,
that a clip scored against its own features stays at or below 0.1, that a baseline with a
missing or unknown feature is rejected with `StressDetectorError`, that clips of a few
milliseconds (down to one sample) are either analysed or rejected with `StressDetectorError`,
and that an empty clip is rejected with `StressDetectorError`.
