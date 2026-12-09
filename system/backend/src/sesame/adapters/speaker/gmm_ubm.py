"""Classical speaker encoder: MFCC features and a GMM-UBM with MAP-adapted means.

This is the baseline of Reynolds, Quatieri and Dunn, "Speaker Verification Using Adapted
Gaussian Mixture Models", Digital Signal Processing, 2000. Speech is described frame by frame
by mel-frequency cepstral coefficients and their deltas. A universal background model (UBM),
a diagonal-covariance Gaussian mixture trained on many speakers, models speech in general; a
speaker model is the UBM with its means moved towards the speaker's frames by MAP adaptation,
and a test is scored by the average log-likelihood ratio of its frames between the speaker
model and the UBM.

The port compares two voiceprints, never a voiceprint and raw frames, so a voiceprint holds
the sufficient statistics of its frames on the UBM: for each component, the number of frames
it is responsible for and the whitened sum of their offsets from its mean. MAP adaptation and
the log-likelihood ratio need nothing else, and the statistics of several takes add up to the
statistics of all their frames, which is how enrollment pools the takes.

The UBM is read from a NumPy `.npz` file that also stores the MFCC settings it was trained
with, so test clips are always described exactly like the training data. NumPy, librosa and
scikit-learn are imported only when the encoder is built or used, so importing this module
costs nothing and the fakes keep working without them.
"""

import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from sesame.config import PathSettings
from sesame.domain.models import AudioClip, Embedding
from sesame.ports.speaker import SpeakerEncoderError

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

logger = logging.getLogger(__name__)

GMM_UBM_ENCODER_NAME = "gmm-ubm-mfcc"
# Folder of the UBM inside the models folder and name of its file.
UBM_MODEL_FOLDER = "ubm"
UBM_FILE_NAME = "ubm.npz"
# Relevance factor of the MAP adaptation, the value used by Reynolds et al. (2000), who found
# performance insensitive to it over a wide range.
RELEVANCE_FACTOR = 16.0

# Keys of the arrays stored in the UBM file.
_WEIGHTS = "weights"
_MEANS = "means"
_VARIANCES = "variances"
_SAMPLE_RATE = "sample_rate_hz"
_N_MFCC = "n_mfcc"
_N_MELS = "n_mels"
_FRAME = "frame_s"
_HOP = "hop_s"
_DELTA_WIDTH = "delta_width"
# Clips are stored as little-endian float32, the format of `AudioClip`.
_CLIP_DTYPE = "<f4"
# The delta filter of librosa needs an odd window of at least three frames.
_MIN_DELTA_WIDTH = 3


class UbmMissingError(SpeakerEncoderError):
    """Raised when the UBM file does not exist."""


class UbmInvalidError(SpeakerEncoderError):
    """Raised when a UBM file, or the MFCC settings stored with it, are not valid."""


@dataclass(frozen=True)
class MfccSettings:
    """How a clip is turned into feature frames; the UBM is trained and used with the same.

    Attributes:
        sample_rate_hz: Rate clips are resampled to before analysis, in Hz, positive.
        n_mfcc: Cepstral coefficients kept per frame, positive. The zeroth coefficient, the
            log energy of the frame, is dropped so that loudness does not change the features.
        n_mels: Filters of the mel filter bank, more than `n_mfcc`.
        frame_s: Length of an analysis frame, in seconds, positive.
        hop_s: Step between two frames, in seconds, positive.
        delta_width: Frames over which the deltas are computed, odd and at least 3.
    """

    sample_rate_hz: int
    n_mfcc: int
    n_mels: int
    frame_s: float
    hop_s: float
    delta_width: int

    def __post_init__(self) -> None:
        """Check that the settings describe a valid analysis.

        Raises:
            UbmInvalidError: If a value is out of range or the frames hold no sample.
        """
        if self.sample_rate_hz <= 0 or self.n_mfcc <= 0 or self.n_mels <= self.n_mfcc:
            raise UbmInvalidError(
                "MFCC settings need a positive rate, a positive number of coefficients and "
                f"more mel filters than coefficients, got {self}."
            )
        if self.frame_length < 1 or self.hop_length < 1:
            raise UbmInvalidError(f"Frames and hops must hold at least one sample, got {self}.")
        if self.delta_width < _MIN_DELTA_WIDTH or self.delta_width % 2 == 0:
            raise UbmInvalidError(
                f"The delta width must be odd and at least {_MIN_DELTA_WIDTH}, got {self}."
            )

    @property
    def frame_length(self) -> int:
        """Samples in one analysis frame."""
        return round(self.frame_s * self.sample_rate_hz)

    @property
    def hop_length(self) -> int:
        """Samples between the starts of two frames."""
        return round(self.hop_s * self.sample_rate_hz)

    @property
    def feature_dim(self) -> int:
        """Components of one feature frame: the coefficients followed by their deltas."""
        return 2 * self.n_mfcc


@dataclass(frozen=True)
class UniversalBackgroundModel:
    """A diagonal-covariance Gaussian mixture trained on many speakers, with its features.

    Attributes:
        weights: Mixture weights, shape (components,), positive.
        means: Component means, shape (components, `features.feature_dim`).
        variances: Diagonal covariances, same shape as `means`, positive.
        features: MFCC settings the mixture was trained with.
    """

    weights: "NDArray[np.float64]"
    means: "NDArray[np.float64]"
    variances: "NDArray[np.float64]"
    features: MfccSettings

    @property
    def components(self) -> int:
        """Number of Gaussian components."""
        return int(self.weights.shape[0])

    @property
    def voiceprint_dim(self) -> int:
        """Components of a voiceprint: one count and one whitened offset per Gaussian."""
        return self.components * (self.features.feature_dim + 1)


class GmmUbmSpeakerEncoder:
    """Computes GMM-UBM voiceprints and scores them by average log-likelihood ratio.

    Attributes:
        name: Name of the model, stored in every voiceprint it produces.
    """

    def __init__(self, ubm_path: Path) -> None:
        """Load the UBM and the libraries the features need.

        Args:
            ubm_path: The `.npz` file written by `save_ubm`, by default
                `<paths.models_dir>/ubm/ubm.npz` (see `default_ubm_path`).

        Raises:
            UbmMissingError: If `ubm_path` is not a file.
            UbmInvalidError: If the file is not a valid UBM.
        """
        self.name: str = GMM_UBM_ENCODER_NAME
        if not ubm_path.is_file():
            raise UbmMissingError(
                f"UBM not found at {ubm_path}: train it with `system/experiments/train_ubm.py`."
            )
        # Imported here so that a missing library fails when the encoder is built, not in the
        # middle of a verification.
        import librosa  # noqa: F401  # pyright: ignore[reportUnusedImport, reportMissingTypeStubs]

        self._ubm: UniversalBackgroundModel = load_ubm(ubm_path)
        self._mixture: Any = _to_mixture(self._ubm)
        logger.info("Loaded a GMM-UBM speaker encoder with %d components.", self._ubm.components)

    def embed(self, clip: AudioClip) -> Embedding:
        """Compute the voiceprint of a single clip: the statistics of its frames on the UBM.

        Args:
            clip: Mono clip, at any sample rate; it is resampled to the rate of the UBM.

        Returns:
            The voiceprint, with `model` equal to `name` and `components * (2 * n_mfcc + 1)`
            components: first the frame count of every Gaussian, then their whitened offsets.

        Raises:
            SpeakerEncoderError: If the clip is empty or too short to compute the deltas.
        """
        return self._voiceprint(self._statistics(clip))

    def score(self, enrolled: Embedding, probe: Embedding) -> float:
        """Score two voiceprints by their average log-likelihood ratio against the UBM.

        Each voiceprint gives a speaker model by MAP adaptation of the UBM means, and the
        frames of the other voiceprint are scored by the average log-likelihood ratio between
        that model and the UBM. The two directions are averaged so that the score does not
        depend on the order of the arguments.

        Args:
            enrolled: Voiceprint stored at enrollment, from `enroll` or `embed`.
            probe: Voiceprint of the clip being verified, from `embed`.

        Returns:
            The symmetric average log-likelihood ratio, per frame, unbounded; positive when
            the voiceprints are more alike than speech in general.

        Raises:
            SpeakerEncoderError: If either voiceprint was not produced by this model, has the
                wrong dimension or holds no frame.
        """
        enrolled_counts, enrolled_offsets = self._unpack(enrolled)
        probe_counts, probe_offsets = self._unpack(probe)
        forward = _average_llr(enrolled_counts, enrolled_offsets, probe_counts, probe_offsets)
        backward = _average_llr(probe_counts, probe_offsets, enrolled_counts, enrolled_offsets)
        result = (forward + backward) / 2
        if not math.isfinite(result):
            raise SpeakerEncoderError(
                "The log-likelihood ratio of these voiceprints is not finite."
            )
        return result

    def enroll(self, clips: Sequence[AudioClip]) -> Embedding:
        """Pool the frames of several takes into one voiceprint.

        The statistics of the takes are summed, which gives the statistics of all their frames
        together, so the speaker model is adapted on every enrollment frame at once, as in
        Reynolds et al. (2000), and longer takes weigh more because they hold more speech.

        Args:
            clips: At least one clip of the same speaker, at any sample rate.

        Returns:
            The enrolled voiceprint, with `model` equal to `name` and the dimension of the
            voiceprints returned by `embed`.

        Raises:
            SpeakerEncoderError: If `clips` is empty or any clip cannot be embedded.
        """
        if not clips:
            raise SpeakerEncoderError("Enrollment needs at least one clip.")
        statistics = [self._statistics(clip) for clip in clips]
        total = statistics[0].copy()
        for other in statistics[1:]:
            total += other
        return self._voiceprint(total)

    def _statistics(self, clip: AudioClip) -> "NDArray[np.float64]":
        """Compute the frame counts and whitened offsets of a clip on the UBM.

        Args:
            clip: Mono clip, at any sample rate.

        Returns:
            The counts of every Gaussian followed by their whitened offsets, flattened.

        Raises:
            SpeakerEncoderError: If the clip cannot be turned into feature frames.
        """
        import numpy as np

        frames = extract_features(clip, self._ubm.features)
        # Responsibility of every Gaussian for every frame, shape (frames, components).
        posteriors = cast("NDArray[np.float64]", self._mixture.predict_proba(frames))
        counts = posteriors.sum(axis=0)
        offsets = posteriors.T @ frames - counts[:, np.newaxis] * self._ubm.means
        whitened = offsets / np.sqrt(self._ubm.variances)
        return np.concatenate([counts, whitened.ravel()])

    def _voiceprint(self, statistics: "NDArray[np.float64]") -> Embedding:
        """Wrap statistics in a voiceprint of this model.

        Args:
            statistics: Counts followed by whitened offsets, flattened.

        Returns:
            The voiceprint.
        """
        values = cast("list[float]", statistics.tolist())
        return Embedding(values=tuple(values), model=self.name)

    def _unpack(self, voiceprint: Embedding) -> "tuple[NDArray[np.float64], NDArray[np.float64]]":
        """Split a voiceprint into its counts and whitened offsets.

        Args:
            voiceprint: A voiceprint from `embed` or `enroll`.

        Returns:
            The counts, shape (components,), and the offsets, shape (components, feature_dim).

        Raises:
            SpeakerEncoderError: If the voiceprint is of another model, has the wrong
                dimension, or its counts are negative or add up to no frame.
        """
        import numpy as np

        if voiceprint.model != self.name:
            raise SpeakerEncoderError(
                f"Voiceprint of model {voiceprint.model!r} cannot be scored by {self.name!r}."
            )
        if voiceprint.dim != self._ubm.voiceprint_dim:
            raise SpeakerEncoderError(
                f"Voiceprint has {voiceprint.dim} components, this UBM expects "
                f"{self._ubm.voiceprint_dim}."
            )
        values = np.asarray(voiceprint.values, dtype=np.float64)
        components = self._ubm.components
        counts = values[:components]
        if bool((counts < 0).any()) or float(counts.sum()) <= 0.0:
            raise SpeakerEncoderError("Cannot score a voiceprint that holds no frame.")
        offsets = values[components:].reshape(components, self._ubm.features.feature_dim)
        return counts, offsets


def default_ubm_path(paths: PathSettings) -> Path:
    """Return where the UBM is kept inside the models folder.

    Args:
        paths: Shared folders of the settings.

    Returns:
        The path `<models_dir>/ubm/ubm.npz`.
    """
    return paths.models_dir / UBM_MODEL_FOLDER / UBM_FILE_NAME


def extract_features(clip: AudioClip, settings: MfccSettings) -> "NDArray[np.float64]":
    """Describe a clip by its MFCC and delta frames.

    The UBM must be trained on frames from this same function, so that training and testing
    see identical features.

    Args:
        clip: Mono clip, at any sample rate; it is resampled to `settings.sample_rate_hz`.
        settings: How the frames are computed.

    Returns:
        The frames, shape (frames, `settings.feature_dim`): the coefficients without the
        zeroth, then their deltas.

    Raises:
        SpeakerEncoderError: If the clip is empty, or too short for one delta window.
    """
    import librosa  # pyright: ignore[reportMissingTypeStubs]
    import numpy as np

    samples = np.frombuffer(clip.samples, dtype=_CLIP_DTYPE).astype(np.float64)
    if samples.size == 0:
        raise SpeakerEncoderError("Cannot compute a voiceprint of an empty clip.")
    rosa = cast(Any, librosa)
    if clip.sample_rate_hz != settings.sample_rate_hz:
        samples = cast(
            "NDArray[np.float64]",
            rosa.resample(samples, orig_sr=clip.sample_rate_hz, target_sr=settings.sample_rate_hz),
        )
    if samples.size < settings.frame_length:
        raise SpeakerEncoderError("The clip is shorter than one analysis frame.")
    cepstra = cast(
        "NDArray[np.float64]",
        rosa.feature.mfcc(
            y=samples,
            sr=settings.sample_rate_hz,
            n_mfcc=settings.n_mfcc + 1,
            n_fft=settings.frame_length,
            hop_length=settings.hop_length,
            n_mels=settings.n_mels,
            center=False,
        ),
    )[1:]
    if cepstra.shape[1] < settings.delta_width:
        raise SpeakerEncoderError(
            f"The clip holds {cepstra.shape[1]} frames, fewer than the "
            f"{settings.delta_width} the deltas need."
        )
    deltas = cast("NDArray[np.float64]", rosa.feature.delta(cepstra, width=settings.delta_width))
    frames = np.vstack([cepstra, deltas]).T
    if not bool(np.isfinite(frames).all()):
        raise SpeakerEncoderError("The features of the clip are not finite.")
    return frames


def save_ubm(path: Path, mixture: Any, features: MfccSettings) -> None:  # noqa: ANN401
    """Write a trained mixture and its MFCC settings to a UBM file.

    Args:
        path: File to write, normally from `default_ubm_path`; its folder is created.
        mixture: A fitted scikit-learn `GaussianMixture` with diagonal covariances, trained on
            frames from `extract_features` with `features`.
        features: MFCC settings the mixture was trained with.

    Raises:
        UbmInvalidError: If the mixture does not have diagonal covariances matching the
            feature dimension.
    """
    import numpy as np

    if mixture.covariance_type != "diag":
        raise UbmInvalidError("The UBM must have diagonal covariances.")
    ubm = UniversalBackgroundModel(
        weights=np.asarray(mixture.weights_, dtype=np.float64),
        means=np.asarray(mixture.means_, dtype=np.float64),
        variances=np.asarray(mixture.covariances_, dtype=np.float64),
        features=features,
    )
    _check_ubm(ubm)
    path.parent.mkdir(parents=True, exist_ok=True)
    # A file object, because NumPy appends `.npz` to a path given without that suffix.
    with path.open("wb") as file:
        # Typed as Any so that the arrays are not taken for the keyword arguments of `savez`.
        arrays: dict[str, Any] = {
            _WEIGHTS: ubm.weights,
            _MEANS: ubm.means,
            _VARIANCES: ubm.variances,
            _SAMPLE_RATE: np.asarray(features.sample_rate_hz),
            _N_MFCC: np.asarray(features.n_mfcc),
            _N_MELS: np.asarray(features.n_mels),
            _FRAME: np.asarray(features.frame_s),
            _HOP: np.asarray(features.hop_s),
            _DELTA_WIDTH: np.asarray(features.delta_width),
        }
        np.savez(file, **arrays)


def load_ubm(path: Path) -> UniversalBackgroundModel:
    """Read a UBM file written by `save_ubm`.

    Args:
        path: The `.npz` file.

    Returns:
        The UBM with its MFCC settings.

    Raises:
        UbmInvalidError: If the file cannot be read or does not describe a valid UBM.
    """
    import zipfile

    import numpy as np

    try:
        # Pickles are refused: a model file must never be able to run code when loaded.
        with np.load(path, allow_pickle=False) as data:
            arrays = {key: np.asarray(data[key]) for key in _ALL_KEYS}
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as error:
        raise UbmInvalidError(f"Cannot read the UBM at {path}: {error}") from error
    features = MfccSettings(
        sample_rate_hz=int(arrays[_SAMPLE_RATE]),
        n_mfcc=int(arrays[_N_MFCC]),
        n_mels=int(arrays[_N_MELS]),
        frame_s=float(arrays[_FRAME]),
        hop_s=float(arrays[_HOP]),
        delta_width=int(arrays[_DELTA_WIDTH]),
    )
    ubm = UniversalBackgroundModel(
        weights=arrays[_WEIGHTS].astype(np.float64),
        means=arrays[_MEANS].astype(np.float64),
        variances=arrays[_VARIANCES].astype(np.float64),
        features=features,
    )
    _check_ubm(ubm)
    return ubm


_ALL_KEYS = (
    _WEIGHTS,
    _MEANS,
    _VARIANCES,
    _SAMPLE_RATE,
    _N_MFCC,
    _N_MELS,
    _FRAME,
    _HOP,
    _DELTA_WIDTH,
)


def _check_ubm(ubm: UniversalBackgroundModel) -> None:
    """Check that the arrays of a UBM fit together.

    Args:
        ubm: The model to check.

    Raises:
        UbmInvalidError: If a shape does not match, a value is not finite, or a weight or a
            variance is not positive.
    """
    import numpy as np

    components = ubm.weights.shape[0] if ubm.weights.ndim == 1 else 0
    expected = (components, ubm.features.feature_dim)
    if components < 1 or ubm.means.shape != expected or ubm.variances.shape != expected:
        raise UbmInvalidError(
            f"UBM arrays do not match: weights {ubm.weights.shape}, means {ubm.means.shape}, "
            f"variances {ubm.variances.shape}, {ubm.features.feature_dim} features per frame."
        )
    arrays = (ubm.weights, ubm.means, ubm.variances)
    if not all(bool(np.isfinite(array).all()) for array in arrays):
        raise UbmInvalidError("UBM parameters must be finite.")
    if bool((ubm.weights <= 0).any()) or bool((ubm.variances <= 0).any()):
        raise UbmInvalidError("UBM weights and variances must be positive.")


def _to_mixture(ubm: UniversalBackgroundModel) -> Any:  # noqa: ANN401
    """Build a scikit-learn mixture with the parameters of the UBM, ready to score frames.

    Args:
        ubm: The model, already checked.

    Returns:
        A fitted `GaussianMixture` with diagonal covariances.
    """
    import numpy as np
    from sklearn.mixture import GaussianMixture  # pyright: ignore[reportMissingTypeStubs]

    mixture = cast(Any, GaussianMixture(n_components=ubm.components, covariance_type="diag"))
    mixture.weights_ = ubm.weights
    mixture.means_ = ubm.means
    mixture.covariances_ = ubm.variances
    # scikit-learn scores frames with the Cholesky factors of the precisions, which for a
    # diagonal covariance are the inverse standard deviations.
    mixture.precisions_cholesky_ = 1.0 / np.sqrt(ubm.variances)
    mixture.n_features_in_ = ubm.features.feature_dim
    return mixture


def _average_llr(
    model_counts: "NDArray[np.float64]",
    model_offsets: "NDArray[np.float64]",
    data_counts: "NDArray[np.float64]",
    data_offsets: "NDArray[np.float64]",
) -> float:
    """Average log-likelihood ratio of one voiceprint's frames between a speaker model and the UBM.

    The speaker model is the UBM with every mean moved by MAP adaptation (Reynolds et al.,
    2000): the whitened shift of component k is `offset_k / (count_k + r)`, with r the
    relevance factor. Frames are aligned to the components by the UBM posteriors, as in the
    linear scoring of Glembek et al., "Comparison of Scoring Methods Used in Speaker
    Recognition with Joint Factor Analysis", ICASSP 2009, keeping the quadratic term. For a
    frame x and a shift d of component k, the log-likelihood ratio is then
    `d . z - |d|^2 / 2`, with z the whitened offset of x from the UBM mean, so summing over
    the frames needs only their counts and summed offsets.

    Args:
        model_counts: Frame counts of the voiceprint that gives the speaker model.
        model_offsets: Whitened offsets of that voiceprint, shape (components, feature_dim).
        data_counts: Frame counts of the voiceprint whose frames are scored, total positive.
        data_offsets: Whitened offsets of those frames.

    Returns:
        The log-likelihood ratio, per frame.
    """
    import numpy as np

    shifts = model_offsets / (model_counts + RELEVANCE_FACTOR)[:, np.newaxis]
    gain = float(np.sum(shifts * data_offsets))
    cost = float(np.sum(data_counts * np.sum(shifts * shifts, axis=1))) / 2
    return (gain - cost) / float(data_counts.sum())
