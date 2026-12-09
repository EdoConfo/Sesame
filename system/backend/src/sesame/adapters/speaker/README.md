# Speaker adapters

Implementations of the port in `sesame/ports/speaker.py`:

| Port | What it does |
| --- | --- |
| `SpeakerEncoder` | Turns a clip into a voiceprint, enrolls a speaker from several takes and scores two voiceprints |

## ECAPA-TDNN (`ecapa.py`)

`EcapaSpeakerEncoder` uses the SpeechBrain model `speechbrain/spkrec-ecapa-voxceleb`
(Desplanques et al., *ECAPA-TDNN*, Interspeech 2020), pre-trained on VoxCeleb.

- Build it with the folders of the settings, `EcapaSpeakerEncoder(settings.paths)`. The weights
  are read from `<paths.models_dir>/ecapa`, where `scripts/download_models.py --only ecapa`
  puts them; `SESAME_MODELS_DIR` overrides the folder. If they are missing the constructor
  raises `EcapaModelMissingError`, a `SpeakerEncoderError`, saying how to download them.
- The adapter never downloads anything and writes nothing: SpeechBrain reads the files in
  place, without the symbolic links Windows refuses, and runs on the CPU.
- `embed` resamples the clip to the model rate (16 kHz) and returns a 192-dimensional
  voiceprint scaled to unit length. An empty clip, or one too short for the model, raises
  `SpeakerEncoderError`.
- `score` is the cosine similarity of two voiceprints, in [-1, 1].
- `enroll` averages the unit-length voiceprints of the takes, so no single take weighs more.
- SpeechBrain and PyTorch are imported only when the encoder is built, never when the module
  is imported.

Its tests in `tests/adapters/speaker/test_ecapa.py` need the weights and are marked `model`;
run them with `uv run pytest -m model`.

## MFCC + GMM-UBM (`gmm_ubm.py`)

`GmmUbmSpeakerEncoder` is the classical baseline of Reynolds, Quatieri and Dunn, *Speaker
Verification Using Adapted Gaussian Mixture Models*, Digital Signal Processing, 2000, built on
librosa (MFCC) and scikit-learn (Gaussian mixture).

- Build it with the path of the UBM, normally `GmmUbmSpeakerEncoder(default_ubm_path(settings.paths))`,
  which is `<paths.models_dir>/ubm/ubm.npz`. The UBM is trained by
  `system/experiments/train_ubm.py`; if the file is missing the constructor raises
  `UbmMissingError`, and if it is not a valid UBM `UbmInvalidError`, both `SpeakerEncoderError`.
- The UBM file is a NumPy `.npz` archive written by `save_ubm`: the weights, means and diagonal
  variances of the mixture, plus the `MfccSettings` it was trained with (rate, coefficients,
  mel filters, frame and hop length, delta width). It is read with pickles refused, so loading
  a file never runs code.
- Features come from `extract_features`, which the training script uses too: the clip is
  resampled to the rate of the UBM, then each frame holds the MFCCs without the zeroth (the
  log energy, so that loudness does not count) followed by their deltas. A clip with fewer
  frames than the delta window raises `SpeakerEncoderError`.
- `embed` returns the statistics of the clip's frames on the UBM, `components * (2 * n_mfcc + 1)`
  values: the frame count of each Gaussian, then the whitened sum of the offsets of its frames
  from its mean. MAP adaptation and the log-likelihood ratio need nothing else.
- `enroll` sums the statistics of the takes, which equals the statistics of all their frames
  together: the speaker model is adapted on every enrollment frame at once.
- `score` adapts the UBM means to each voiceprint by MAP with relevance factor 16, then takes
  the average log-likelihood ratio, per frame, of the other voiceprint's frames between that
  model and the UBM, with the frames aligned to the Gaussians by the UBM posteriors (linear
  scoring with the quadratic term, Glembek et al., ICASSP 2009). The two directions are
  averaged so that the score is symmetric. It is unbounded: positive means the two voiceprints
  are more alike than speech in general.
- Voiceprints are only comparable with the same UBM: training a new UBM makes the stored ones
  useless, so users must enroll again.
- NumPy, librosa and scikit-learn are imported only when the encoder is built or used.

Its tests in `tests/adapters/speaker/test_gmm_ubm.py` train a tiny UBM on synthetic signals
inside the test, so they run offline. The contract suite also runs on the real UBM of the
models folder; that run is marked `model` and runs with `uv run pytest -m model`.

## Fake (`fake.py`) — tests only

`FakeSpeakerEncoder` lets the services and the API run offline, with no model.

- The voiceprint has 16 components: the share of the clip's power at 16 frequencies spaced
  logarithmically between 100 Hz and 3800 Hz, measured with the Goertzel algorithm, each under
  a square root so that every voiceprint has unit length.
- `score` is the cosine similarity of two voiceprints, in [0, 1]; a clip against itself
  scores 1. Loudness and duration do not change the voiceprint, only the shape of the spectrum.
- `enroll` averages the voiceprints of the takes.
- An empty or digitally silent clip raises `SpeakerEncoderError`, as does scoring a voiceprint
  of another model or of another dimension.

It is deterministic and uses no randomness. **It is not speaker recognition**: two people
saying the same thing in a similar voice look alike to it, so real voices always go through
the real adapters.

## Contract suite

Every adapter here must pass the contract suite in `tests/contracts/test_speaker_encoder.py`.
To run it against a new adapter, subclass the contract class in `tests/adapters/speaker/` and
override `make_adapter`, as `tests/adapters/speaker/test_fake.py` does for the fake:

```python
class TestMySpeakerEncoder(SpeakerEncoderContract):
    def make_adapter(self) -> SpeakerEncoder:
        return MySpeakerEncoder()
```

The suite never assumes a range for the score, since cosine similarity and log-likelihood
ratios have different scales: it checks that a clip scores highest against itself, that the
score is symmetric and finite, and that the dimension of the voiceprint is fixed.
