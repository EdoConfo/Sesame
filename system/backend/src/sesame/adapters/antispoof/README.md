# Anti-spoofing adapters

Implementations of the port in `sesame/ports/antispoof.py`:

| Port | What it does |
| --- | --- |
| `SpoofDetector` | Scores the probability that a clip is a live human voice rather than a replay or a synthetic voice, in [0, 1] |

## Fake (`fake.py`) — tests only

`FakeSpoofDetector` lets the services and the API run offline, with no model.

- Every clip that was never marked gets the default bona fide probability, 1 unless another
  value in [0, 1] is passed to the constructor (`default_bonafide_prob`).
- A test marks a clip as a replay or a synthetic voice with `mark(clip)`, which gives it a
  bona fide probability of 0, or sets any probability in [0, 1] with
  `mark(clip, bonafide_prob)`; marking a clip again replaces its probability.
- A clip is identified by `clip_hash`, the SHA-256 of its sample rate and samples, so only a
  clip with the same samples at the same rate gets the probability set for it.
- A probability outside [0, 1] raises `ModelError` as soon as it is passed, not when the
  clip is scored.
- A clip with no samples raises `SpoofDetectorError`, marked or not; any clip with at least
  one sample is scored.

It is deterministic and uses no randomness. **It detects nothing**: real voices always go
through the real adapters.

## Contract suite

Every adapter here must pass the contract suite in `tests/contracts/test_spoof_detector.py`.
To run it against a new adapter, subclass the contract class in `tests/adapters/antispoof/`
and override `make_adapter`, as `tests/adapters/antispoof/test_fake.py` does for the fake:

```python
class TestMyDetector(SpoofDetectorContract):
    def make_adapter(self) -> SpoofDetector:
        return MyDetector()
```

Synthetic tones and noise are neither live voices nor replays, so the suite never checks
whether a clip is judged bona fide: it checks that the detector is named, that every clip of
normal length gets a probability in [0, 1], that the same samples always get the same score
whatever was scored before, that clips of a few milliseconds (down to one sample) are either
scored or rejected with `SpoofDetectorError`, and that an empty clip is rejected with
`SpoofDetectorError`.
