# Audio adapters

Implementations of the ports in `sesame/ports/audio.py`:

| Port | What it does |
| --- | --- |
| `AudioDecoder` | Turns an uploaded file into a mono clip at the configured rate (`audio.sample_rate_hz`) |
| `VoiceActivityDetector` | Finds the stretches of speech in a clip and trims the silence around them |

## Decoder (`decoder.py`)

`SoundfileAudioDecoder` reads uploads with libsndfile (through `soundfile`) and resamples them
with `soxr`, both from the `audio` extra:

| Format | Read by | Typical source |
| --- | --- | --- |
| WAV, FLAC | libsndfile | Recorder scripts |
| Ogg (Vorbis, Opus), MP3 | libsndfile | Firefox, other tools |
| WebM (Opus) | `ffmpeg` | Chrome, Firefox |

Every file is mixed down to mono by averaging its channels and resampled to the requested rate
(`audio.sample_rate_hz`). WebM goes through `ffmpeg`, which does the mixing and resampling
itself. Nothing is written to disk: the file goes in and the samples come out through pipes.

The libraries are imported only when a decoder is built, so importing the module needs none of
them. A sample that is not a finite number raises `AudioDecodeError`.

### Installing ffmpeg

WebM needs the `ffmpeg` program on the `PATH`; without it, decoding a WebM file raises
`FfmpegMissingError` (an `AudioDecodeError`) and every other format still works.

- macOS: `brew install ffmpeg`
- Windows: `winget install --id Gyan.FFmpeg`, then open a new terminal

The WebM tests in `tests/adapters/audio/test_decoder.py` are skipped when `ffmpeg` is missing.

## Voice activity detector (`silero.py`)

`SileroVoiceActivityDetector` runs [Silero VAD](https://github.com/snakers4/silero-vad) on the
CPU with PyTorch, using the `silero-vad` package of the `audio` extra and its reference
post-processing (`get_speech_timestamps`) with the default parameters.

- **Weights**: read only from `silero-vad/silero_vad.jit` inside `paths.models_dir`
  (`SESAME_MODELS_DIR`); nothing is downloaded at run time. If the file is missing, building
  the detector raises `SileroModelMissingError` with the command to fetch it:
  `uv run --project system/backend python scripts/download_models.py --only silero-vad`.
- **Rates**: the model works at 16 kHz; clips at any other rate are resampled with `soxr`
  before scoring, and the segments are still given in seconds of the original clip.
- **Margin**: the model adds no padding of its own; `trim` widens each stretch by the margin
  it is built with (`audio.vad_margin_s`), clips it to the clip and merges stretches whose
  margins overlap.
- **State**: the model is recurrent, so a lock keeps two clips from being scored at once, and
  its state is reset for every clip: the same clip always gives the same segments.

PyTorch, `silero-vad` and `soxr` are imported only when the detector is built or used. The
tests that need the weights are marked `model` and run with `uv run pytest -m model`.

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
`make_adapter`, as `tests/adapters/audio/test_fake.py` does for the fakes and
`tests/adapters/audio/test_decoder.py` for the real decoder, which needs no model weights and
therefore runs by default. `tests/adapters/audio/test_silero.py` runs it on the Silero
detector under the `model` marker, since it needs the weights:

```python
class TestMyVoiceActivityDetector(VoiceActivityDetectorContract):
    def make_adapter(self) -> VoiceActivityDetector:
        return MyVoiceActivityDetector(load_settings().audio.vad_margin_s)
```
