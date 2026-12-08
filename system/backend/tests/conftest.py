"""Shared pytest fixtures for the backend tests."""

import pytest

from tests.audio_fixtures import silence, to_wav_bytes, tone

# A tone in the middle of the speech band, long enough for any model window.
_TONE_FREQ_HZ = 440.0
_CLIP_SECONDS = 1.0


@pytest.fixture
def wav_bytes_tone() -> bytes:
    """Return a one-second 440 Hz tone as in-memory 16 kHz mono WAV bytes."""
    return to_wav_bytes(tone(_TONE_FREQ_HZ, _CLIP_SECONDS))


@pytest.fixture
def wav_bytes_silence() -> bytes:
    """Return one second of silence as in-memory 16 kHz mono WAV bytes."""
    return to_wav_bytes(silence(_CLIP_SECONDS))
