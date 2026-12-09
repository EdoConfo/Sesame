# Anti-spoofing adapters

Implementations of the port in `sesame/ports/antispoof.py`:

| Port | What it does |
| --- | --- |
| `SpoofDetector` | Scores the probability that a clip is a live human voice rather than a replay or a synthetic voice, in [0, 1] |

## AASIST (`aasist.py`)

`AasistSpoofDetector` runs AASIST (Jung et al., ICASSP 2022) with the weights published by
the authors, trained on ASVspoof 2019 LA. Build it with `AasistSpoofDetector(settings.paths,
settings.audio)`.

- The weights are read only from `paths.models_dir / "aasist" / "AASIST.pth"`; nothing is
  downloaded. If the file is missing, the constructor raises `AasistModelMissingError` (a
  `SpoofDetectorError`) saying to run
  `uv run --project system/backend python scripts/download_models.py --only aasist`.
- Clips must be at 16 kHz, the rate of the training data; the detector never resamples and
  rejects other rates with `SpoofDetectorError`.
- A clip shorter than `audio.min_speech_s` is rejected with `SpoofDetectorError`.
- The model reads windows of 64600 samples (about 4 s). A clip is cut into consecutive
  windows without overlap; a window shorter than that, including a whole clip under 4 s, is
  repeated until it fills it, as the reference code does.
- The score of a window is the softmax of the two output logits at the bona fide class
  (index 1); the score of the clip is the mean of its windows, each with the same weight.
- PyTorch and the model code are imported only when the detector is built, and the model
  runs on the CPU on every platform.

The model code in `aasist_model/` is copied unchanged from `clovaai/aasist`, commit
`a04c9863f63d44471dde8a6abcb3b082b07cd1d1` (the commit of the weights), with its MIT
`LICENSE`; the window length is read from its `AASIST.conf`. The folder is excluded from ruff
and pyright and is never edited.

The tests that need the weights are marked `model`: run them with `uv run pytest -m model`.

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
