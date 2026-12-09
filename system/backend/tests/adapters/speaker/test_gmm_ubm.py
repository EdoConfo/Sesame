"""Tests for the GMM-UBM speaker encoder: the contract suite plus its own behaviour.

Most tests use a tiny UBM trained inside the test on synthetic signals, so they need no
download. The contract suite also runs on the real UBM from the models folder of the settings
(`SESAME_MODELS_DIR`); that run is marked `model` and runs with `uv run pytest -m model`.
"""

import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray
from sklearn.mixture import GaussianMixture

from sesame.adapters.speaker.gmm_ubm import (
    GMM_UBM_ENCODER_NAME,
    RELEVANCE_FACTOR,
    GmmUbmSpeakerEncoder,
    MfccSettings,
    UbmInvalidError,
    UbmMissingError,
    default_ubm_path,
    extract_features,
    load_ubm,
    save_ubm,
)
from sesame.config import PathSettings, load_settings
from sesame.domain.models import AudioClip, Embedding
from sesame.ports.speaker import SpeakerEncoder, SpeakerEncoderError
from tests.audio_fixtures import (
    DEFAULT_SAMPLE_RATE_HZ,
    Samples,
    concat,
    noise,
    speech_like,
    tone,
)
from tests.contracts.test_speaker_encoder import (
    CLIP_S,
    HIGH_TONE_HZ,
    MID_TONE_HZ,
    NOISE_SEED,
    SpeakerEncoderContract,
)

# Small settings keep the test UBM fast to train; the real ones are chosen by the training
# script.
TEST_FEATURES = MfccSettings(
    sample_rate_hz=DEFAULT_SAMPLE_RATE_HZ,
    n_mfcc=12,
    n_mels=24,
    frame_s=0.025,
    hop_s=0.01,
    delta_width=9,
)
TEST_COMPONENTS = 8
TRAINING_SEED = 0
# Keeps the variances of the synthetic data away from zero, since pure tones barely vary.
TRAINING_REG_COVAR = 1e-3
# Training signals stand in for many speakers; none is a signal of the contract suite.
TRAINING_TONES_HZ = (150.0, 300.0, 600.0, 1000.0, 1500.0, 2500.0, 3500.0)
TRAINING_NOISE_SEEDS = (1, 2)
TRAINING_SPEECH_S = 2.0
LONG_CLIP_S = 2.0
# Rate of a phone call; the encoder resamples it to the rate of the UBM.
PHONE_RATE_HZ = 8000
# A clip of a few frames is too short for the delta window.
TOO_SHORT_S = 0.05
SCORE_RELATIVE_TOLERANCE = 1e-9
# Libraries that only the constructor or the methods may load.
HEAVY_MODULES = ("numpy", "librosa", "sklearn")


def _clip(samples: Samples, sample_rate_hz: int = DEFAULT_SAMPLE_RATE_HZ) -> AudioClip:
    """Wrap synthetic samples in a clip.

    Args:
        samples: Mono samples in [-1, 1].
        sample_rate_hz: Sampling rate, in Hz.

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), sample_rate_hz)


def _training_mixture() -> GaussianMixture:
    """Train a tiny UBM on synthetic signals.

    Returns:
        The fitted mixture, with diagonal covariances.
    """
    signals = [tone(freq, CLIP_S) for freq in TRAINING_TONES_HZ]
    signals += [noise(CLIP_S, seed) for seed in TRAINING_NOISE_SEEDS]
    signals.append(speech_like(TRAINING_SPEECH_S))
    frames = np.vstack([extract_features(_clip(signal), TEST_FEATURES) for signal in signals])
    mixture = GaussianMixture(
        n_components=TEST_COMPONENTS,
        covariance_type="diag",
        random_state=TRAINING_SEED,
        reg_covar=TRAINING_REG_COVAR,
    )
    return mixture.fit(frames)


@pytest.fixture(scope="module")
def ubm_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Train the tiny UBM once and save it where the models folder would keep it.

    Returns:
        The path of the UBM file.
    """
    models_dir = tmp_path_factory.mktemp("models")
    path = default_ubm_path(PathSettings(models_dir=models_dir, data_dir=models_dir))
    save_ubm(path, _training_mixture(), TEST_FEATURES)
    return path


@pytest.fixture
def encoder(ubm_path: Path) -> GmmUbmSpeakerEncoder:
    """Build the encoder on the tiny UBM.

    Returns:
        The encoder.
    """
    return GmmUbmSpeakerEncoder(ubm_path)


class TestGmmUbmSpeakerEncoder(SpeakerEncoderContract):
    """The GMM-UBM encoder on a UBM trained in the test passes the contract suite."""

    @pytest.fixture(autouse=True)
    def _use_test_ubm(self, ubm_path: Path) -> None:
        """Remember the UBM trained for this module."""
        self._ubm_path = ubm_path

    def make_adapter(self) -> SpeakerEncoder:
        """Build the encoder on the tiny UBM.

        Returns:
            The encoder.
        """
        return GmmUbmSpeakerEncoder(self._ubm_path)


@pytest.mark.model
class TestGmmUbmSpeakerEncoderOnTrainedUbm(SpeakerEncoderContract):
    """The GMM-UBM encoder on the UBM of the models folder passes the contract suite."""

    def make_adapter(self) -> SpeakerEncoder:
        """Build the encoder on the UBM of the models folder.

        Returns:
            The encoder.
        """
        return GmmUbmSpeakerEncoder(default_ubm_path(load_settings().paths))


def _frame_by_frame_llr(model: Embedding, clip: AudioClip, ubm_path: Path) -> float:
    """Score the frames of a clip against a MAP-adapted model, one frame at a time.

    It follows Reynolds et al. (2000) directly, with the frames aligned to the components by
    the UBM posteriors, so that the compact computation of the encoder can be checked.

    Args:
        model: Voiceprint of the encoder, giving the speaker model.
        clip: Clip whose frames are scored.
        ubm_path: The UBM file of the encoder.

    Returns:
        The average log-likelihood ratio of the frames between the speaker model and the UBM.
    """
    ubm = load_ubm(ubm_path)
    values = np.asarray(model.values)
    counts = values[: ubm.components]
    offsets = values[ubm.components :].reshape(ubm.components, -1)
    stds = np.sqrt(ubm.variances)
    adapted = ubm.means + stds * offsets / (counts + RELEVANCE_FACTOR)[:, np.newaxis]
    frames = extract_features(clip, ubm.features)
    mixture = GaussianMixture(n_components=ubm.components, covariance_type="diag")
    mixture.weights_ = ubm.weights
    mixture.means_ = ubm.means
    mixture.covariances_ = ubm.variances
    mixture.precisions_cholesky_ = 1.0 / stds
    posteriors: NDArray[np.float64] = mixture.predict_proba(frames)

    def log_density(means: NDArray[np.float64]) -> NDArray[np.float64]:
        """Log-density of every frame under every component, shape (frames, components)."""
        squared = ((frames[:, np.newaxis, :] - means) / stds) ** 2
        return -0.5 * (squared + np.log(2 * np.pi * ubm.variances)).sum(axis=2)

    ratios = (posteriors * (log_density(adapted) - log_density(ubm.means))).sum(axis=1)
    return float(ratios.mean())


def test_import_does_not_load_heavy_libraries() -> None:
    """Importing the module leaves NumPy, librosa and scikit-learn unloaded."""
    # A fresh interpreter, because the test session has already loaded them.
    check = (
        "import sys\n"
        "import sesame.adapters.speaker.gmm_ubm\n"
        f"loaded = [name for name in {HEAVY_MODULES!r} if name in sys.modules]\n"
        "sys.exit(1 if loaded else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", check], check=False)

    assert result.returncode == 0


def test_name_is_the_gmm_ubm_model(encoder: GmmUbmSpeakerEncoder) -> None:
    """Voiceprints are tagged with the name of the GMM-UBM model."""
    assert encoder.name == GMM_UBM_ENCODER_NAME


def test_default_path_is_in_the_ubm_folder(tmp_path: Path) -> None:
    """The UBM is looked for in the `ubm` folder of the models folder."""
    paths = PathSettings(models_dir=tmp_path, data_dir=tmp_path)

    assert default_ubm_path(paths) == tmp_path / "ubm" / "ubm.npz"


def test_missing_ubm_raises(tmp_path: Path) -> None:
    """Without a UBM the encoder says how to train one."""
    with pytest.raises(UbmMissingError, match="train_ubm.py"):
        GmmUbmSpeakerEncoder(tmp_path / "ubm.npz")


def test_missing_ubm_is_a_speaker_encoder_error(tmp_path: Path) -> None:
    """Callers that handle the port error also handle a missing UBM."""
    with pytest.raises(SpeakerEncoderError):
        GmmUbmSpeakerEncoder(tmp_path / "ubm.npz")


def test_file_that_is_not_a_ubm_raises(tmp_path: Path) -> None:
    """A file that is not a UBM is rejected when the encoder is built."""
    path = tmp_path / "ubm.npz"
    path.write_bytes(b"not a model")

    with pytest.raises(UbmInvalidError):
        GmmUbmSpeakerEncoder(path)


def test_ubm_round_trips_through_its_file(ubm_path: Path) -> None:
    """A saved UBM is read back with the same parameters and MFCC settings."""
    mixture = _training_mixture()

    ubm = load_ubm(ubm_path)

    assert ubm.features == TEST_FEATURES
    # Wrap the fitted parameters: older scikit-learn stubs type them as optional.
    np.testing.assert_array_equal(ubm.weights, np.asarray(mixture.weights_))
    np.testing.assert_array_equal(ubm.means, np.asarray(mixture.means_))
    np.testing.assert_array_equal(ubm.variances, np.asarray(mixture.covariances_))


def test_ubm_without_diagonal_covariances_cannot_be_saved(tmp_path: Path) -> None:
    """Only diagonal-covariance mixtures are saved, as the scoring assumes."""
    frames = np.random.default_rng(TRAINING_SEED).normal(size=(50, TEST_FEATURES.feature_dim))
    mixture = GaussianMixture(n_components=2, covariance_type="full", random_state=0)

    with pytest.raises(UbmInvalidError):
        save_ubm(tmp_path / "ubm.npz", mixture.fit(frames), TEST_FEATURES)


def test_even_delta_width_is_rejected() -> None:
    """The delta window must be centred on a frame."""
    with pytest.raises(UbmInvalidError):
        replace(TEST_FEATURES, delta_width=TEST_FEATURES.delta_width + 1)


def test_features_are_cepstra_and_deltas() -> None:
    """Every frame holds the coefficients without the zeroth, then their deltas."""
    frames = extract_features(_clip(speech_like(CLIP_S)), TEST_FEATURES)

    assert frames.shape[1] == 2 * TEST_FEATURES.n_mfcc


def test_voiceprint_holds_counts_and_offsets_of_every_component(
    encoder: GmmUbmSpeakerEncoder,
) -> None:
    """A voiceprint has one count and one whitened offset per Gaussian."""
    clip = _clip(speech_like(CLIP_S))
    values = encoder.embed(clip).values
    frames = extract_features(clip, TEST_FEATURES)

    assert len(values) == TEST_COMPONENTS * (TEST_FEATURES.feature_dim + 1)
    assert sum(values[:TEST_COMPONENTS]) == pytest.approx(frames.shape[0])


def test_enroll_of_one_clip_equals_its_embedding(encoder: GmmUbmSpeakerEncoder) -> None:
    """Enrolling a single take gives the voiceprint of that take."""
    clip = _clip(noise(CLIP_S, NOISE_SEED))

    assert encoder.enroll([clip]) == encoder.embed(clip)


def test_enroll_pools_the_frames_of_the_takes(encoder: GmmUbmSpeakerEncoder) -> None:
    """The enrolled statistics are the sum of the statistics of the takes."""
    clips = [_clip(tone(MID_TONE_HZ, CLIP_S)), _clip(speech_like(CLIP_S))]
    first, second = (encoder.embed(clip).values for clip in clips)

    enrolled = encoder.enroll(clips)

    assert enrolled.values == pytest.approx([a + b for a, b in zip(first, second, strict=True)])


def test_score_is_the_average_log_likelihood_ratio(
    encoder: GmmUbmSpeakerEncoder, ubm_path: Path
) -> None:
    """The score averages, in both directions, the frame-by-frame log-likelihood ratio."""
    first_clip = _clip(speech_like(CLIP_S))
    second_clip = _clip(concat(tone(MID_TONE_HZ, CLIP_S / 2), noise(CLIP_S / 2, NOISE_SEED)))
    first, second = encoder.embed(first_clip), encoder.embed(second_clip)

    expected = (
        _frame_by_frame_llr(first, second_clip, ubm_path)
        + _frame_by_frame_llr(second, first_clip, ubm_path)
    ) / 2

    assert encoder.score(first, second) == pytest.approx(expected, rel=SCORE_RELATIVE_TOLERANCE)


def test_longer_take_of_the_same_signal_beats_another_signal(
    encoder: GmmUbmSpeakerEncoder,
) -> None:
    """Two takes of the same tone score higher together than with a different tone."""
    enrolled = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S)))
    same = encoder.embed(_clip(tone(MID_TONE_HZ, LONG_CLIP_S)))
    other = encoder.embed(_clip(tone(HIGH_TONE_HZ, LONG_CLIP_S)))

    assert encoder.score(enrolled, same) > encoder.score(enrolled, other)


def test_other_rates_are_resampled(encoder: GmmUbmSpeakerEncoder) -> None:
    """A tone recorded at another rate still matches the same tone better than another one."""
    enrolled = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S)))
    resampled = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S, PHONE_RATE_HZ), PHONE_RATE_HZ))
    other = encoder.embed(_clip(tone(HIGH_TONE_HZ, CLIP_S)))

    assert resampled.dim == enrolled.dim
    assert encoder.score(enrolled, resampled) > encoder.score(enrolled, other)


def test_clip_too_short_for_the_deltas_raises(encoder: GmmUbmSpeakerEncoder) -> None:
    """A clip with fewer frames than the delta window cannot be embedded."""
    with pytest.raises(SpeakerEncoderError):
        encoder.embed(_clip(tone(MID_TONE_HZ, TOO_SHORT_S)))


def test_voiceprint_without_frames_cannot_be_scored(encoder: GmmUbmSpeakerEncoder) -> None:
    """A voiceprint whose counts add up to no frame is rejected."""
    own = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S)))
    empty = Embedding(values=(0.0,) * own.dim, model=own.model)

    with pytest.raises(SpeakerEncoderError):
        encoder.score(own, empty)
