# ASR adapters

Implementations of the port in `sesame/ports/asr.py`:

| Port | What it does |
| --- | --- |
| `Transcriber` | Turns a clip into the raw recognized text, with word timestamps, in the requested language |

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
