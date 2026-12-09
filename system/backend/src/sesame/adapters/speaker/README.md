# Speaker adapters

Implementations of the port in `sesame/ports/speaker.py`:

| Port | What it does |
| --- | --- |
| `SpeakerEncoder` | Turns a clip into a voiceprint, enrolls a speaker from several takes and scores two voiceprints |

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
