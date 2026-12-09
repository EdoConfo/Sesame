# ASR adapters

Implementations of the port in `sesame/ports/asr.py`:

| Port | What it does |
| --- | --- |
| `Transcriber` | Turns a clip into the raw recognized text, with word timestamps, in the requested language |

## faster-whisper (`faster_whisper.py`)

`FasterWhisperTranscriber(asr, paths)` runs Whisper through faster-whisper (CTranslate2) on
macOS and Windows.

- **Weights**: read only from `paths.models_dir / "faster-whisper-<asr.model>"`, the folder
  `scripts/download_models.py` creates (`faster-whisper-large-v3` with the defaults). Nothing
  is downloaded: a missing folder or `model.bin` raises `FasterWhisperModelMissingError` with
  the command to run.
- **Settings**: model size from `asr.model`, numeric precision from `asr.compute_type`
  (`int8` by default). The device is `"auto"`: CUDA when an NVIDIA card is available,
  otherwise the CPU.
- **Decoding**: the language passed to `transcribe` is given to the model, so it never guesses
  it; word timestamps are on; the voice activity filter bundled with faster-whisper skips the
  stretches without speech, so silence gives empty text instead of invented phrases.
- **Output**: the text exactly as the model wrote it, only stripped of surrounding spaces;
  normalization is up to the services. Word timings are clipped to the clip and kept in time
  order, since Whisper rounds them to its 20 ms frame step.
- **Input**: clips must be at 16 kHz (`audio.sample_rate_hz`); another rate raises
  `FasterWhisperSampleRateError` instead of being misread.

faster-whisper is imported only when the transcriber is built. The contract suite and the
tests on the real model are marked `model` and run with `uv run pytest -m model` once the
weights are downloaded; the other tests replace faster-whisper with a stub and run offline.

## Fake (`fake.py`) — tests only

`FakeTranscriber` lets the services and the API run offline, with no model.

- A test scripts the text for a clip with `register(clip, text)`; the clip is identified by
  `clip_hash`, the SHA-256 of its sample rate and samples, so only a clip with the same
  samples at the same rate gets that text back.
- Any other clip gives an empty transcript with no words.
- The words of the scripted text (split on whitespace) share the clip in equal slots, in
  order, so their timestamps always lie inside the clip.
- The transcript's language is the one passed in; it never changes the text, which is
  returned exactly as scripted, not normalized.

It is deterministic and uses no randomness. **It recognizes nothing**: real voices always go
through the real adapters.

## Contract suite

Every adapter here must pass the contract suite in `tests/contracts/test_transcriber.py`.
To run it against a new adapter, subclass the contract class in `tests/adapters/asr/` and
override `make_adapter`, as `tests/adapters/asr/test_fake.py` does for the fake:

```python
class TestMyTranscriber(TranscriberContract):
    def make_adapter(self) -> Transcriber:
        return MyTranscriber()
```

Synthetic tones and noise carry no words, so the suite never checks the recognized text: it
checks that the transcript is in the requested language, that word timestamps are in time
order and inside the clip (with 20 ms of tolerance for the frame step of the model), and that
silence gives empty or blank text.
