# Audio adapters

Implementations of the ports in `sesame/ports/audio.py`:

| Port | What it does |
| --- | --- |
| `AudioDecoder` | Turns an uploaded file into a mono clip at the configured rate (`audio.sample_rate_hz`) |
| `VoiceActivityDetector` | Finds the stretches of speech in a clip and trims the silence around them |

## Fake (`fake.py`) — tests only

`FakeAudioDecoder` and `FakeVoiceActivityDetector` let the services and the API run offline,
with no codec library and no model.

- The decoder reads only uncompressed integer PCM WAV (8, 16, 24 or 32-bit) with the standard
  `wave` module, averages the channels and resamples by linear interpolation. Any other format
  raises `AudioDecodeError`.
- The detector splits the clip into 10 ms frames and calls speech every frame louder than
  -40 dBFS, so any tone or noise counts as speech. `trim` keeps each stretch plus the margin it
  is built with (`audio.vad_margin_s`), merging stretches whose margins overlap.

Both are deterministic and use no randomness. **They are not real speech processing**: uploads
from users always go through the real adapters.

## Contract suite

Every adapter here must pass the contract suite in `tests/contracts/test_audio.py`. To run it
against a new adapter, subclass the contract classes in `tests/adapters/audio/` and override
`make_adapter`, as `tests/adapters/audio/test_fake.py` does for the fakes:

```python
class TestMyVoiceActivityDetector(VoiceActivityDetectorContract):
    def make_adapter(self) -> VoiceActivityDetector:
        return MyVoiceActivityDetector(load_settings().audio.vad_margin_s)
```
