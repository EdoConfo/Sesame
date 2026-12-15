"""Typed settings of the backend, loaded from a YAML configuration file.

Every threshold, limit and engine choice comes from `config/default.yaml`, or from
the file named by the `SESAME_CONFIG` environment variable. The settings are frozen:
changes made at runtime (demo mode, thresholds) build a new `Settings` object in
memory with `with_demo_mode` and `with_thresholds`, and the file is never rewritten.

The pool of personal questions is read from `config/questions/en.yaml` and `it.yaml`
by `load_question_pool`, which parses the YAML here and leaves the checks of the pool
itself to `domain/questions.py`.
"""

import logging
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, TypeVar, cast

import yaml

from sesame.domain.models import Question
from sesame.domain.questions import QuestionPoolError, pool_from_dicts

logger = logging.getLogger(__name__)

CONFIG_ENV_VAR = "SESAME_CONFIG"
MODELS_DIR_ENV_VAR = "SESAME_MODELS_DIR"
DATA_DIR_ENV_VAR = "SESAME_DATA_DIR"

# The defaults sit next to the package sources: src/sesame/config.py -> config/.
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "default.yaml"
DEFAULT_QUESTIONS_DIR = DEFAULT_CONFIG_PATH.parent / "questions"

Normalization = Literal["minmax", "zscore"]
AsrEngine = Literal["faster_whisper", "mlx_whisper"]
Language = Literal["en", "it"]
Encoder = Literal["ecapa", "gmm_ubm"]
StorageBackend = Literal["memory", "supabase"]
Profile = Literal["fake", "real"]

_NORMALIZATIONS: tuple[Normalization, ...] = ("minmax", "zscore")
_ASR_ENGINES: tuple[AsrEngine, ...] = ("faster_whisper", "mlx_whisper")
_LANGUAGES: tuple[Language, ...] = ("en", "it")
_ENCODERS: tuple[Encoder, ...] = ("ecapa", "gmm_ubm")
_STORAGE_BACKENDS: tuple[StorageBackend, ...] = ("memory", "supabase")
_PROFILES: tuple[Profile, ...] = ("fake", "real")

_Choice = TypeVar("_Choice", bound=str)


class ConfigError(Exception):
    """Raised when the configuration file cannot be read or holds an invalid value."""


@dataclass(frozen=True)
class AudioSettings:
    """Format and length limits of the audio clips.

    Attributes:
        sample_rate_hz: Sample rate after pre-processing, in Hz.
        min_speech_s: Shortest stretch of speech a clip must contain, in seconds.
        max_clip_s: Longest clip accepted, in seconds.
        vad_margin_s: Silence kept around detected speech when trimming, in seconds.
    """

    sample_rate_hz: int
    min_speech_s: float
    max_clip_s: float
    vad_margin_s: float


@dataclass(frozen=True)
class ScoreNormParams:
    """Normalization parameters of one kind of score.

    Attributes:
        min: Lowest expected score, used by min-max normalization.
        max: Highest expected score, used by min-max normalization.
        mean: Mean score, used by z-score normalization.
        std: Standard deviation of the score, used by z-score normalization.
    """

    min: float
    max: float
    mean: float
    std: float


@dataclass(frozen=True)
class NormParams:
    """Normalization parameters of the voice, answers and digits scores.

    Attributes:
        voice: Parameters of the speaker verification score.
        answers: Parameters of the answers score.
        digits: Parameters of the digits score.
    """

    voice: ScoreNormParams
    answers: ScoreNormParams
    digits: ScoreNormParams


@dataclass(frozen=True)
class FusionWeights:
    """Weights of the normalized scores in the fused identity score.

    Attributes:
        voice: Weight of the speaker verification score, non-negative.
        answers: Weight of the answers score, non-negative.
        digits: Weight of the digits score, non-negative.
    """

    voice: float
    answers: float
    digits: float


@dataclass(frozen=True)
class VerificationSettings:
    """Step-up thresholds, score normalization and fusion.

    Attributes:
        t_low: Identity score on the name below which the most questions are asked.
        t_high: Identity score on the name at or above which the fewest questions are asked.
        t_final: Fused identity score needed to accept.
        t_voice: Normalized voice score needed to accept, checked on its own before the fusion,
            in (0, 1].
        normalization: Score normalization applied before fusion.
        norm_params: Normalization parameters for each kind of score.
        weights: Weights of the normalized scores in the fusion.
        session_ttl_s: Time a verification session stays valid, in seconds.
    """

    t_low: float
    t_high: float
    t_final: float
    t_voice: float
    normalization: Normalization
    norm_params: NormParams
    weights: FusionWeights
    session_ttl_s: float


@dataclass(frozen=True)
class QuestionSettings:
    """Number of personal questions and time to answer them.

    Attributes:
        pool_size: Questions in the pool of each language.
        assigned_per_user: Questions assigned to each user at enrollment.
        min_asked: Fewest questions asked at a verification.
        max_asked: Most questions asked at a verification.
        answer_timeout_s: Time to answer each question, in seconds.
    """

    pool_size: int
    assigned_per_user: int
    min_asked: int
    max_asked: int
    answer_timeout_s: float


@dataclass(frozen=True)
class EnrollmentSettings:
    """Enrollments in progress, kept in memory between requests.

    Attributes:
        ttl_s: Time after its start when an unfinished enrollment is dropped, in seconds.
    """

    ttl_s: float


@dataclass(frozen=True)
class ChallengeSettings:
    """One-time digit challenge.

    Attributes:
        digits: Number of digits to repeat.
        timeout_s: Time to repeat them, measured by the server, in seconds.
    """

    digits: int
    timeout_s: float


@dataclass(frozen=True)
class LockoutSettings:
    """Lock on a claimed name after repeated failures.

    Attributes:
        max_failures: Failed attempts that lock the name.
        duration_min: Length of the lock, in minutes.
    """

    max_failures: int
    duration_min: float


@dataclass(frozen=True)
class AsrSettings:
    """Speech recognition engine and model.

    Attributes:
        engine: Whisper implementation to use.
        model: Whisper model name, e.g. `large-v3`.
        compute_type: Numeric precision used by faster-whisper, e.g. `int8`.
        language: Default language of the interface and the transcripts.
    """

    engine: AsrEngine
    model: str
    compute_type: str
    language: Language


@dataclass(frozen=True)
class EnrollmentTakes:
    """Range of name takes recorded at enrollment.

    Attributes:
        min: Fewest takes accepted.
        max: Most takes accepted.
    """

    min: int
    max: int


@dataclass(frozen=True)
class TemplateUpdateSettings:
    """Gradual voiceprint update after an access with a very high score.

    Attributes:
        enabled: Whether the update is applied at all.
        min_score: Voice score needed to update the voiceprint.
        rate: Share of the new embedding mixed into the voiceprint, in [0, 1].
    """

    enabled: bool
    min_score: float
    rate: float


@dataclass(frozen=True)
class SpeakerSettings:
    """Speaker verification.

    Attributes:
        encoder: Speaker model to use.
        enrollment_takes: Range of name takes recorded at enrollment.
        template_update: Gradual voiceprint update.
    """

    encoder: Encoder
    enrollment_takes: EnrollmentTakes
    template_update: TemplateUpdateSettings


@dataclass(frozen=True)
class AntispoofSettings:
    """Anti-spoofing.

    Attributes:
        threshold: Bona fide probability below which a clip is spoofed, in [0, 1].
    """

    threshold: float


@dataclass(frozen=True)
class ProsodySettings:
    """Anti-coercion.

    Attributes:
        stress_threshold: Stress score above which the silent alarm is raised.
    """

    stress_threshold: float


@dataclass(frozen=True)
class StorageSettings:
    """Profile storage.

    Attributes:
        backend: Where profiles are stored.
    """

    backend: StorageBackend


@dataclass(frozen=True)
class ScryptSettings:
    """Cost parameters of scrypt.

    Attributes:
        n: CPU and memory cost, a power of two greater than 1.
        r: Block size.
        p: Parallelization.
        salt_bytes: Length of the random salt, in bytes.
    """

    n: int
    r: int
    p: int
    salt_bytes: int


@dataclass(frozen=True)
class SecuritySettings:
    """Hashing of answers and digits.

    Attributes:
        scrypt: Cost parameters of scrypt.
    """

    scrypt: ScryptSettings


@dataclass(frozen=True)
class PathSettings:
    """Folders shared by every working copy, outside the repository.

    Attributes:
        models_dir: Folder of the model weights.
        data_dir: Folder of the recordings and datasets.
    """

    models_dir: Path
    data_dir: Path


@dataclass(frozen=True)
class Settings:
    """All the settings of the backend.

    Attributes:
        audio: Audio format and limits.
        verification: Step-up thresholds, normalization and fusion.
        questions: Personal questions.
        enrollment: Enrollments in progress.
        challenge: Digit challenge.
        lockout: Lock after repeated failures.
        asr: Speech recognition.
        speaker: Speaker verification.
        antispoof: Anti-spoofing.
        prosody: Anti-coercion.
        storage: Profile storage.
        security: Hashing parameters.
        paths: Shared folders of models and data.
        demo_mode: Whether responses show scores, thresholds and checks.
        profile: Whether the fake or the real adapters are used.
    """

    audio: AudioSettings
    verification: VerificationSettings
    questions: QuestionSettings
    enrollment: EnrollmentSettings
    challenge: ChallengeSettings
    lockout: LockoutSettings
    asr: AsrSettings
    speaker: SpeakerSettings
    antispoof: AntispoofSettings
    prosody: ProsodySettings
    storage: StorageSettings
    security: SecuritySettings
    paths: PathSettings
    demo_mode: bool
    profile: Profile


class _Section:
    """Typed reader of one mapping of the YAML file that remembers the keys it read."""

    def __init__(self, data: Mapping[str, object], name: str) -> None:
        """Wrap a mapping.

        Args:
            data: The mapping read from YAML.
            name: Dotted name of the mapping, used in error messages.
        """
        self._data: Mapping[str, object] = data
        self._name: str = name
        self._read: set[str] = set()

    def _where(self, key: str) -> str:
        return f"{self._name}.{key}" if self._name else key

    def _get(self, key: str) -> object:
        if key not in self._data:
            raise ConfigError(f"Missing key '{self._where(key)}'.")
        self._read.add(key)
        return self._data[key]

    def section(self, key: str) -> "_Section":
        """Return the nested mapping under a key.

        Raises:
            ConfigError: If the key is missing or not a mapping with string keys.
        """
        return _as_section(self._get(key), self._where(key))

    def integer(self, key: str, minimum: int) -> int:
        """Return an integer value of at least `minimum`.

        Raises:
            ConfigError: If the key is missing, not an integer or too small.
        """
        value = self._get(key)
        # A YAML boolean is a Python int: reject it explicitly.
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"'{self._where(key)}' must be an integer.")
        if value < minimum:
            raise ConfigError(f"'{self._where(key)}' must be at least {minimum}.")
        return value

    def number(self, key: str, minimum: float | None = None, positive: bool = False) -> float:
        """Return a finite number, optionally bounded below.

        Args:
            key: Key to read.
            minimum: Smallest value allowed, inclusive, or None for no bound.
            positive: Whether the value must be strictly greater than zero.

        Raises:
            ConfigError: If the key is missing, not a finite number or out of range.
        """
        value = self._get(key)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ConfigError(f"'{self._where(key)}' must be a number.")
        number = float(value)
        if not math.isfinite(number):
            raise ConfigError(f"'{self._where(key)}' must be finite.")
        if minimum is not None and number < minimum:
            raise ConfigError(f"'{self._where(key)}' must be at least {minimum}.")
        if positive and number <= 0:
            raise ConfigError(f"'{self._where(key)}' must be greater than 0.")
        return number

    def fraction(self, key: str) -> float:
        """Return a number in [0, 1].

        Raises:
            ConfigError: If the key is missing, not a number or outside [0, 1].
        """
        value = self.number(key, minimum=0.0)
        if value > 1:
            raise ConfigError(f"'{self._where(key)}' must be at most 1.")
        return value

    def boolean(self, key: str) -> bool:
        """Return a boolean value.

        Raises:
            ConfigError: If the key is missing or not a boolean.
        """
        value = self._get(key)
        if not isinstance(value, bool):
            raise ConfigError(f"'{self._where(key)}' must be true or false.")
        return value

    def text(self, key: str) -> str:
        """Return a non-empty string.

        Raises:
            ConfigError: If the key is missing or not a non-empty string.
        """
        value = self._get(key)
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"'{self._where(key)}' must be a non-empty string.")
        return value

    def choice(self, key: str, options: tuple[_Choice, ...]) -> _Choice:
        """Return a string that is one of `options`.

        Raises:
            ConfigError: If the key is missing or its value is not one of the options.
        """
        value = self._get(key)
        for option in options:
            if value == option:
                return option
        allowed = ", ".join(options)
        raise ConfigError(f"'{self._where(key)}' must be one of: {allowed}.")

    def fail(self, message: str) -> ConfigError:
        """Build an error about this section.

        Args:
            message: What is wrong, as a full sentence.

        Returns:
            The error, for the caller to raise.
        """
        return ConfigError(f"Invalid '{self._name}': {message}")

    def done(self) -> None:
        """Check that every key of the mapping was read.

        Raises:
            ConfigError: If the mapping holds a key the settings do not define.
        """
        unknown = sorted(set(self._data) - self._read)
        if unknown:
            names = ", ".join(f"'{self._where(key)}'" for key in unknown)
            raise ConfigError(f"Unknown key {names}.")


def _as_section(value: object, name: str) -> _Section:
    """Wrap a YAML value as a section, checking that it is a mapping with string keys."""
    if not isinstance(value, dict):
        raise ConfigError(f"'{name or 'the configuration file'}' must be a mapping.")
    data: dict[str, object] = {}
    for key, item in cast("dict[object, object]", value).items():
        if not isinstance(key, str):
            raise ConfigError(f"'{name}' has a key that is not a string.")
        data[key] = item
    return _Section(data, name)


def _audio(section: _Section) -> AudioSettings:
    settings = AudioSettings(
        sample_rate_hz=section.integer("sample_rate_hz", minimum=1),
        min_speech_s=section.number("min_speech_s", positive=True),
        max_clip_s=section.number("max_clip_s", positive=True),
        vad_margin_s=section.number("vad_margin_s", minimum=0.0),
    )
    section.done()
    if settings.min_speech_s > settings.max_clip_s:
        raise section.fail("min_speech_s must not exceed max_clip_s.")
    return settings


def _score_norm(section: _Section) -> ScoreNormParams:
    params = ScoreNormParams(
        min=section.number("min"),
        max=section.number("max"),
        mean=section.number("mean"),
        std=section.number("std", positive=True),
    )
    section.done()
    if params.max <= params.min:
        raise section.fail("max must be greater than min.")
    return params


def _norm_params(section: _Section) -> NormParams:
    params = NormParams(
        voice=_score_norm(section.section("voice")),
        answers=_score_norm(section.section("answers")),
        digits=_score_norm(section.section("digits")),
    )
    section.done()
    return params


def _weights(section: _Section) -> FusionWeights:
    weights = FusionWeights(
        voice=section.number("voice", minimum=0.0),
        answers=section.number("answers", minimum=0.0),
        digits=section.number("digits", minimum=0.0),
    )
    section.done()
    # All-zero weights would make every fused score zero, whatever the evidence.
    if weights.voice + weights.answers + weights.digits <= 0:
        raise section.fail("at least one weight must be greater than 0.")
    return weights


def _check_step_up(t_low: float, t_high: float) -> None:
    """Check that the step-up thresholds split the scores into three ordered zones."""
    if t_low > t_high:
        raise ConfigError("Invalid 'verification': t_low must not exceed t_high.")


def _check_voice_needed(weights: FusionWeights, t_final: float) -> None:
    """Check that the answers and the digits alone cannot reach the final threshold.

    Someone who stole the answers and repeats the digits gets the full answers and digits
    scores, so only the voice may lift the fused score to `t_final` (README, Threat model).

    Args:
        weights: Weights of the normalized scores in the fusion.
        t_final: Fused identity score needed to accept.

    Raises:
        ConfigError: If `weights.answers + weights.digits` is not below `t_final`.
    """
    if weights.answers + weights.digits >= t_final:
        raise ConfigError(
            "Invalid 'verification': weights.answers + weights.digits must be below t_final."
        )


def _check_voice_threshold(t_voice: float) -> None:
    """Check that the voice threshold is above zero.

    Args:
        t_voice: Voice score needed to accept, already known to be in [0, 1].

    Raises:
        ConfigError: If `t_voice` is 0.
    """
    # A name that is not enrolled has a voice score of 0 and no right answer: with a
    # threshold of 0 it would pass the voice check and end with the silent alarm, which
    # grants apparent access, instead of being rejected.
    if t_voice <= 0:
        raise ConfigError("Invalid 'verification': t_voice must be greater than 0.")


def _verification(section: _Section) -> VerificationSettings:
    settings = VerificationSettings(
        t_low=section.number("t_low"),
        t_high=section.number("t_high"),
        t_final=section.number("t_final"),
        t_voice=section.fraction("t_voice"),
        normalization=section.choice("normalization", _NORMALIZATIONS),
        norm_params=_norm_params(section.section("norm_params")),
        weights=_weights(section.section("weights")),
        session_ttl_s=section.number("session_ttl_s", positive=True),
    )
    section.done()
    _check_step_up(settings.t_low, settings.t_high)
    _check_voice_threshold(settings.t_voice)
    _check_voice_needed(settings.weights, settings.t_final)
    return settings


def _questions(section: _Section) -> QuestionSettings:
    settings = QuestionSettings(
        pool_size=section.integer("pool_size", minimum=1),
        assigned_per_user=section.integer("assigned_per_user", minimum=1),
        # At least one question is always asked: the name alone is too easy to record.
        min_asked=section.integer("min_asked", minimum=1),
        max_asked=section.integer("max_asked", minimum=1),
        answer_timeout_s=section.number("answer_timeout_s", positive=True),
    )
    section.done()
    if settings.min_asked > settings.max_asked:
        raise section.fail("min_asked must not exceed max_asked.")
    if not settings.max_asked <= settings.assigned_per_user <= settings.pool_size:
        raise section.fail("max_asked <= assigned_per_user <= pool_size must hold.")
    # Each name draws its assigned set and a decoy set of the same size from the pool, and
    # the two sets are disjoint, so the pool must hold both.
    if 2 * settings.assigned_per_user > settings.pool_size:
        raise section.fail("2 * assigned_per_user <= pool_size must hold.")
    return settings


def _enrollment(section: _Section) -> EnrollmentSettings:
    settings = EnrollmentSettings(ttl_s=section.number("ttl_s", positive=True))
    section.done()
    return settings


def _challenge(section: _Section) -> ChallengeSettings:
    settings = ChallengeSettings(
        digits=section.integer("digits", minimum=1),
        timeout_s=section.number("timeout_s", positive=True),
    )
    section.done()
    return settings


def _lockout(section: _Section) -> LockoutSettings:
    settings = LockoutSettings(
        max_failures=section.integer("max_failures", minimum=1),
        duration_min=section.number("duration_min", positive=True),
    )
    section.done()
    return settings


def _asr(section: _Section) -> AsrSettings:
    settings = AsrSettings(
        engine=section.choice("engine", _ASR_ENGINES),
        model=section.text("model"),
        compute_type=section.text("compute_type"),
        language=section.choice("language", _LANGUAGES),
    )
    section.done()
    return settings


def _enrollment_takes(section: _Section) -> EnrollmentTakes:
    takes = EnrollmentTakes(
        min=section.integer("min", minimum=1),
        max=section.integer("max", minimum=1),
    )
    section.done()
    if takes.min > takes.max:
        raise section.fail("min must not exceed max.")
    return takes


def _template_update(section: _Section) -> TemplateUpdateSettings:
    settings = TemplateUpdateSettings(
        enabled=section.boolean("enabled"),
        min_score=section.number("min_score"),
        rate=section.fraction("rate"),
    )
    section.done()
    return settings


def _speaker(section: _Section) -> SpeakerSettings:
    settings = SpeakerSettings(
        encoder=section.choice("encoder", _ENCODERS),
        enrollment_takes=_enrollment_takes(section.section("enrollment_takes")),
        template_update=_template_update(section.section("template_update")),
    )
    section.done()
    return settings


def _antispoof(section: _Section) -> AntispoofSettings:
    settings = AntispoofSettings(threshold=section.fraction("threshold"))
    section.done()
    return settings


def _prosody(section: _Section) -> ProsodySettings:
    settings = ProsodySettings(stress_threshold=section.number("stress_threshold"))
    section.done()
    return settings


def _storage(section: _Section) -> StorageSettings:
    settings = StorageSettings(backend=section.choice("backend", _STORAGE_BACKENDS))
    section.done()
    return settings


def _security(section: _Section) -> SecuritySettings:
    scrypt = section.section("scrypt")
    params = ScryptSettings(
        n=scrypt.integer("n", minimum=2),
        r=scrypt.integer("r", minimum=1),
        p=scrypt.integer("p", minimum=1),
        salt_bytes=scrypt.integer("salt_bytes", minimum=1),
    )
    scrypt.done()
    section.done()
    # scrypt requires the cost to be a power of two (Percival, 2009, section 6).
    if params.n & (params.n - 1):
        raise scrypt.fail("n must be a power of two.")
    return SecuritySettings(scrypt=params)


def _folder(section: _Section, key: str, env_var: str) -> Path:
    """Return a folder from the environment if set, else from the file."""
    from_file = section.text(key)
    from_env = os.environ.get(env_var, "").strip()
    return Path(from_env or from_file).expanduser()


def _paths(section: _Section) -> PathSettings:
    settings = PathSettings(
        models_dir=_folder(section, "models_dir", MODELS_DIR_ENV_VAR),
        data_dir=_folder(section, "data_dir", DATA_DIR_ENV_VAR),
    )
    section.done()
    return settings


def _settings(root: _Section) -> Settings:
    settings = Settings(
        audio=_audio(root.section("audio")),
        verification=_verification(root.section("verification")),
        questions=_questions(root.section("questions")),
        enrollment=_enrollment(root.section("enrollment")),
        challenge=_challenge(root.section("challenge")),
        lockout=_lockout(root.section("lockout")),
        asr=_asr(root.section("asr")),
        speaker=_speaker(root.section("speaker")),
        antispoof=_antispoof(root.section("antispoof")),
        prosody=_prosody(root.section("prosody")),
        storage=_storage(root.section("storage")),
        security=_security(root.section("security")),
        paths=_paths(root.section("paths")),
        demo_mode=root.boolean("demo_mode"),
        profile=root.choice("profile", _PROFILES),
    )
    root.done()
    return settings


def config_path(path: Path | None = None) -> Path:
    """Return the configuration file to load.

    Args:
        path: Explicit file, which wins over everything else.

    Returns:
        `path` if given, else the file named by `SESAME_CONFIG` if set, else the defaults.
    """
    if path is not None:
        return path
    from_env = os.environ.get(CONFIG_ENV_VAR, "").strip()
    return Path(from_env).expanduser() if from_env else DEFAULT_CONFIG_PATH


def load_settings(path: Path | None = None) -> Settings:
    """Load and validate the settings from a YAML file.

    The file is only read, never written. `SESAME_MODELS_DIR` and `SESAME_DATA_DIR`,
    when set, replace the folders given in the file.

    Args:
        path: File to load; when None, `SESAME_CONFIG` or the defaults are used.

    Returns:
        The validated, frozen settings.

    Raises:
        ConfigError: If the file cannot be read or parsed, a key is missing or unknown,
            or a value is invalid.
    """
    source = config_path(path)
    data = _read_yaml(source, "configuration file")
    settings = _settings(_as_section(data, ""))
    logger.info("Loaded settings from %s (profile %s).", source, settings.profile)
    return settings


def with_demo_mode(settings: Settings, enabled: bool) -> Settings:
    """Return a copy of the settings with demo mode turned on or off, in memory only.

    Args:
        settings: Current settings.
        enabled: Whether demo mode is on.

    Returns:
        New settings; the configuration file is not changed.
    """
    return replace(settings, demo_mode=enabled)


def with_thresholds(
    settings: Settings,
    *,
    t_low: float | None = None,
    t_high: float | None = None,
    t_final: float | None = None,
    t_voice: float | None = None,
    antispoof: float | None = None,
    stress: float | None = None,
) -> Settings:
    """Return a copy of the settings with new thresholds, in memory only.

    Thresholds left as None keep their current value. The new values are validated
    like those in the file.

    Args:
        settings: Current settings.
        t_low: New lower step-up threshold.
        t_high: New upper step-up threshold.
        t_final: New threshold on the fused identity score.
        t_voice: New threshold on the voice score alone, in (0, 1].
        antispoof: New bona fide probability threshold, in [0, 1].
        stress: New stress threshold.

    Returns:
        New settings; the configuration file is not changed.

    Raises:
        ConfigError: If a value is not finite, `t_low` exceeds `t_high`, `t_voice` is
            outside (0, 1], `antispoof` is outside [0, 1], or the answers and digits weights
            alone reach `t_final`.
    """
    values: dict[str, float | None] = {
        "t_low": t_low,
        "t_high": t_high,
        "t_final": t_final,
        "t_voice": t_voice,
        "antispoof": antispoof,
        "stress": stress,
    }
    for name, value in values.items():
        if value is not None and not math.isfinite(value):
            raise ConfigError(f"Threshold '{name}' must be finite.")
    for name in ("t_voice", "antispoof"):
        value = values[name]
        if value is not None and not 0 <= value <= 1:
            raise ConfigError(f"Threshold '{name}' must be in [0, 1].")
    verification = replace(
        settings.verification,
        t_low=settings.verification.t_low if t_low is None else t_low,
        t_high=settings.verification.t_high if t_high is None else t_high,
        t_final=settings.verification.t_final if t_final is None else t_final,
        t_voice=settings.verification.t_voice if t_voice is None else t_voice,
    )
    _check_step_up(verification.t_low, verification.t_high)
    _check_voice_threshold(verification.t_voice)
    _check_voice_needed(verification.weights, verification.t_final)
    return replace(
        settings,
        verification=verification,
        antispoof=replace(
            settings.antispoof,
            threshold=settings.antispoof.threshold if antispoof is None else antispoof,
        ),
        prosody=replace(
            settings.prosody,
            stress_threshold=settings.prosody.stress_threshold if stress is None else stress,
        ),
    )


def _read_yaml(source: Path, what: str) -> object:
    """Read and parse one YAML file.

    Args:
        source: File to read.
        what: Short description of the file, used in error messages.

    Returns:
        The parsed content.

    Raises:
        ConfigError: If the file cannot be read or parsed.
    """
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as error:
        raise ConfigError(f"Cannot read the {what} {source}: {error}") from error
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ConfigError(f"Cannot parse the {what} {source}: {error}") from error


def _question_entries(data: object, source: Path) -> list[dict[str, str]]:
    """Check that a parsed question file is a list of mappings from strings to strings.

    Args:
        data: Content of the file as parsed from YAML.
        source: The file, used in error messages.

    Returns:
        The entries, ready for `pool_from_dicts`.

    Raises:
        ConfigError: If the content is not a list or an entry is not a string mapping.
    """
    if not isinstance(data, list):
        raise ConfigError(f"The question file {source} must hold a list.")
    entries: list[dict[str, str]] = []
    for position, entry in enumerate(cast("list[object]", data)):
        if not isinstance(entry, dict):
            raise ConfigError(f"Entry {position} of {source} must be a mapping.")
        checked: dict[str, str] = {}
        for key, value in cast("dict[object, object]", entry).items():
            # An unquoted id such as 12 would load as a number and never match a stored id.
            if not isinstance(key, str) or not isinstance(value, str):
                raise ConfigError(f"Entry {position} of {source} must map strings to strings.")
            checked[key] = value
        entries.append(checked)
    return entries


def load_question_pool(
    pool_size: int, directory: Path = DEFAULT_QUESTIONS_DIR
) -> tuple[Question, ...]:
    """Load the pool of personal questions in English and Italian.

    The two files are parsed here and checked by `domain/questions.py`, which requires the
    same ids in both languages, no repeated id and no blank text.

    Args:
        pool_size: Number of questions the pool must hold, `questions.pool_size` of the
            settings.
        directory: Folder holding `en.yaml` and `it.yaml`.

    Returns:
        One question per id, in the order of the English file.

    Raises:
        ConfigError: If a file cannot be read or parsed, is malformed, the pool fails the
            checks of the domain, or its size differs from `pool_size`.
    """
    parsed = {
        language: _question_entries(
            _read_yaml(directory / f"{language}.yaml", "question file"),
            directory / f"{language}.yaml",
        )
        for language in _LANGUAGES
    }
    try:
        pool = pool_from_dicts(parsed["en"], parsed["it"])
    except QuestionPoolError as error:
        raise ConfigError(f"Invalid question pool in {directory}: {error}") from error
    if len(pool) != pool_size:
        raise ConfigError(
            f"The question pool in {directory} holds {len(pool)} questions, "
            f"but questions.pool_size is {pool_size}."
        )
    logger.info("Loaded %d questions from %s.", len(pool), directory)
    return tuple(pool)
