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
