"""Tests of the configuration loader and its defaults."""

import dataclasses
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from sesame.config import (
    CONFIG_ENV_VAR,
    DATA_DIR_ENV_VAR,
    DEFAULT_CONFIG_PATH,
    MODELS_DIR_ENV_VAR,
    ConfigError,
    load_question_pool,
    load_settings,
    with_demo_mode,
    with_thresholds,
)

Config = dict[str, Any]

PLACEHOLDER_COMMENT = "# placeholder until experiments"

# Keys holding a threshold to be calibrated by the experiments.
THRESHOLD_KEYS: tuple[str, ...] = (
    "t_low",
    "t_high",
    "t_final",
    "t_voice",
    "min_score",
    "threshold",
    "stress_threshold",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every test independent of the variables set on the machine running it."""
    for name in (CONFIG_ENV_VAR, MODELS_DIR_ENV_VAR, DATA_DIR_ENV_VAR):
        monkeypatch.delenv(name, raising=False)


def default_config() -> Config:
    """Return the default configuration file as a plain mapping."""
    data = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def write_config(directory: Path, data: Config) -> Path:
    """Write a configuration mapping to a YAML file and return its path."""
    path = directory / "config.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_defaults_load() -> None:
    """The default file loads and holds the values fixed by the design."""
    settings = load_settings()
    assert settings.audio.sample_rate_hz == 16000
    assert settings.questions.pool_size == 50
    assert settings.questions.min_asked == 2
    assert settings.questions.max_asked == 3
    assert settings.enrollment.ttl_s == 1800
    assert settings.challenge.digits == 6
    assert settings.challenge.timeout_s == 10
    assert settings.lockout.max_failures == 3
    assert settings.lockout.duration_min == 5
    assert settings.asr.engine == "faster_whisper"
    assert settings.asr.model == "large-v3"
    assert settings.asr.language == "en"
    assert settings.speaker.encoder == "ecapa"
    assert (settings.speaker.enrollment_takes.min, settings.speaker.enrollment_takes.max) == (3, 5)
    assert settings.verification.normalization == "minmax"
    assert settings.storage.backend == "memory"
    assert settings.demo_mode is False
    assert settings.profile == "fake"
    assert settings.paths.models_dir == Path("~/sesame-models").expanduser()
    assert settings.paths.data_dir == Path("~/sesame-data").expanduser()


def test_default_fusion_needs_the_voice() -> None:
    """Right answers and digits alone stay below the default final threshold."""
    verification = load_settings().verification
    weights = verification.weights
    assert weights.answers + weights.digits < verification.t_final


def test_settings_are_frozen() -> None:
    """Settings cannot be changed in place."""
    settings = load_settings()
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.demo_mode = True  # type: ignore[misc]


def test_thresholds_marked_as_placeholders() -> None:
    """Every threshold line of the default file says it is a placeholder."""
    lines = DEFAULT_CONFIG_PATH.read_text(encoding="utf-8").splitlines()
    pattern = re.compile(rf"^\s*({'|'.join(THRESHOLD_KEYS)}):")
    threshold_lines = [line for line in lines if pattern.match(line)]
    assert len(threshold_lines) == len(THRESHOLD_KEYS)
    assert all(line.endswith(PLACEHOLDER_COMMENT) for line in threshold_lines)


def _set(path: str, value: object) -> Callable[[Config], None]:
    """Build a change that sets a dotted key of the configuration."""

    def change(data: Config) -> None:
        *parents, last = path.split(".")
        node = data
        for parent in parents:
            node = node[parent]
        node[last] = value

    return change


def _delete(path: str) -> Callable[[Config], None]:
    """Build a change that removes a dotted key of the configuration."""

    def change(data: Config) -> None:
        *parents, last = path.split(".")
        node = data
        for parent in parents:
            node = node[parent]
        del node[last]

    return change


INVALID_CHANGES: dict[str, Callable[[Config], None]] = {
    "sample rate as text": _set("audio.sample_rate_hz", "16k"),
    "sample rate zero": _set("audio.sample_rate_hz", 0),
    "sample rate as boolean": _set("audio.sample_rate_hz", True),
    "negative clip length": _set("audio.max_clip_s", -1.0),
    "speech longer than clip": _set("audio.min_speech_s", 60.0),
    "t_low above t_high": _set("verification.t_low", 0.9),
    "infinite threshold": _set("verification.t_final", float("inf")),
    "voice threshold above one": _set("verification.t_voice", 1.5),
    "negative voice threshold": _set("verification.t_voice", -0.1),
    "zero voice threshold": _set("verification.t_voice", 0.0),
    "missing voice threshold": _delete("verification.t_voice"),
    "unknown normalization": _set("verification.normalization", "rank"),
    "zero std": _set("verification.norm_params.voice.std", 0.0),
    "max below min": _set("verification.norm_params.answers.max", -5.0),
    "negative weight": _set("verification.weights.digits", -0.1),
    "all weights zero": lambda data: data["verification"].update(
        weights={"voice": 0, "answers": 0, "digits": 0}
    ),
    "answers and digits reach t_final": lambda data: data["verification"].update(
        t_final=0.5, weights={"voice": 0.5, "answers": 0.3, "digits": 0.2}
    ),
    "answers and digits above t_final": lambda data: data["verification"].update(
        t_final=0.6, weights={"voice": 0.2, "answers": 0.5, "digits": 0.3}
    ),
    "no question asked": _set("questions.min_asked", 0),
    "min above max asked": _set("questions.min_asked", 4),
    "pool smaller than assigned": _set("questions.pool_size", 5),
    "pool too small for assigned and decoys": _set("questions.pool_size", 15),
    "enrollment expiry zero": _set("enrollment.ttl_s", 0),
    "negative enrollment expiry": _set("enrollment.ttl_s", -60),
    "enrollment expiry as text": _set("enrollment.ttl_s", "30m"),
    "missing enrollment section": _delete("enrollment"),
    "unknown engine": _set("asr.engine", "whisper_cpp"),
    "unknown language": _set("asr.language", "fr"),
    "empty model": _set("asr.model", ""),
    "unknown encoder": _set("speaker.encoder", "xvector"),
    "takes min above max": _set("speaker.enrollment_takes.min", 6),
    "update rate above one": _set("speaker.template_update.rate", 1.5),
    "enabled as text": _set("speaker.template_update.enabled", "yes"),
    "spoof threshold above one": _set("antispoof.threshold", 2.0),
    "unknown storage": _set("storage.backend", "sqlite"),
    "scrypt n not power of two": _set("security.scrypt.n", 1000),
    "demo mode as text": _set("demo_mode", "false"),
    "unknown profile": _set("profile", "mixed"),
    "section not a mapping": _set("lockout", 3),
    "missing key": _delete("challenge.timeout_s"),
    "missing section": _delete("prosody"),
    "unknown key": _set("challenge.retries", 2),
    "unknown section": _set("logging", {"level": "info"}),
}


@pytest.mark.parametrize("change", INVALID_CHANGES.values(), ids=INVALID_CHANGES.keys())
def test_invalid_value_rejected(tmp_path: Path, change: Callable[[Config], None]) -> None:
    """A file with a wrong, missing or unknown key raises ConfigError."""
    data = default_config()
    change(data)
    with pytest.raises(ConfigError):
        load_settings(write_config(tmp_path, data))


def test_unreadable_file_rejected(tmp_path: Path) -> None:
    """A missing file raises ConfigError."""
    with pytest.raises(ConfigError):
        load_settings(tmp_path / "missing.yaml")


def test_malformed_yaml_rejected(tmp_path: Path) -> None:
    """A file that is not valid YAML raises ConfigError."""
    path = tmp_path / "broken.yaml"
    path.write_text("audio: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_settings(path)


def test_explicit_path_loads_that_file(tmp_path: Path) -> None:
    """An explicit path is loaded instead of the defaults."""
    data = default_config()
    data["profile"] = "real"
    assert load_settings(write_config(tmp_path, data)).profile == "real"


def test_env_var_overrides_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SESAME_CONFIG replaces the default file."""
    data = default_config()
    data["demo_mode"] = True
    monkeypatch.setenv(CONFIG_ENV_VAR, str(write_config(tmp_path, data)))
    assert load_settings().demo_mode is True


def test_explicit_path_wins_over_env_var(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicit path wins over SESAME_CONFIG."""
    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "missing.yaml"))
    assert load_settings(DEFAULT_CONFIG_PATH).profile == "fake"


def test_env_vars_override_folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SESAME_MODELS_DIR and SESAME_DATA_DIR replace the folders of the file."""
    monkeypatch.setenv(MODELS_DIR_ENV_VAR, str(tmp_path / "models"))
    monkeypatch.setenv(DATA_DIR_ENV_VAR, str(tmp_path / "data"))
    settings = load_settings()
    assert settings.paths.models_dir == tmp_path / "models"
    assert settings.paths.data_dir == tmp_path / "data"


def test_runtime_changes_stay_in_memory(tmp_path: Path) -> None:
    """Admin changes build new settings and never rewrite the file."""
    path = write_config(tmp_path, default_config())
    before = path.read_bytes()
    settings = load_settings(path)

    changed = with_thresholds(
        with_demo_mode(settings, True),
        t_low=0.1,
        t_high=0.7,
        t_final=0.8,
        t_voice=0.45,
        antispoof=0.6,
        stress=0.9,
    )

    assert changed.demo_mode is True
    assert changed.verification.t_low == 0.1
    assert changed.verification.t_high == 0.7
    assert changed.verification.t_final == 0.8
    assert changed.verification.t_voice == 0.45
    assert changed.antispoof.threshold == 0.6
    assert changed.prosody.stress_threshold == 0.9
    assert settings.demo_mode is False
    assert settings.verification.t_low != 0.1
    assert path.read_bytes() == before
    assert load_settings(path) == settings


def test_runtime_thresholds_keep_unset_values() -> None:
    """Thresholds not given keep their current value."""
    settings = load_settings()
    changed = with_thresholds(settings, t_final=0.72)
    assert changed.verification.t_final == 0.72
    assert changed.verification.t_low == settings.verification.t_low
    assert changed.verification.t_voice == settings.verification.t_voice
    assert changed.antispoof == settings.antispoof
    assert changed.prosody == settings.prosody


@pytest.mark.parametrize(
    "thresholds",
    [
        {"t_low": 0.95},
        {"t_high": -1.0},
        {"t_final": float("nan")},
        {"t_voice": float("nan")},
        {"t_voice": float("inf")},
        {"t_voice": -0.1},
        {"t_voice": 0.0},
        {"t_voice": 1.1},
        {"antispoof": 1.5},
    ],
)
def test_runtime_thresholds_validated(thresholds: dict[str, float]) -> None:
    """Invalid thresholds are rejected at runtime as in the file."""
    with pytest.raises(ConfigError):
        with_thresholds(load_settings(), **thresholds)


def test_runtime_t_voice_accepts_one() -> None:
    """The upper end of (0, 1] is a valid voice threshold, as in the file."""
    assert with_thresholds(load_settings(), t_voice=1.0).verification.t_voice == 1.0


def test_runtime_t_voice_of_zero_is_explained() -> None:
    """A voice threshold of 0 is refused with a message naming `t_voice`."""
    with pytest.raises(ConfigError, match="t_voice must be greater than 0"):
        with_thresholds(load_settings(), t_voice=0.0)


def test_runtime_t_final_needs_the_voice() -> None:
    """A t_final that right answers and digits alone reach is refused at runtime."""
    settings = load_settings()
    weights = settings.verification.weights
    reachable = weights.answers + weights.digits

    for t_final in (reachable, reachable / 2):
        with pytest.raises(ConfigError, match="t_final"):
            with_thresholds(settings, t_final=t_final)

    above = (reachable + 1.0) / 2
    assert with_thresholds(settings, t_final=above).verification.t_final == above


def write_questions(directory: Path, en: object, it: object) -> Path:
    """Write the two question files to a folder and return it."""
    for language, data in (("en", en), ("it", it)):
        path = directory / f"{language}.yaml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return directory


def two_questions(language: str) -> list[dict[str, str]]:
    """Return a valid pool of two questions in one language."""
    return [
        {"id": "q01", "text": f"First question in {language}?"},
        {"id": "q02", "text": f"Second question in {language}?"},
    ]


def test_default_question_pool_loads() -> None:
    """The shipped question files hold the configured number of questions in both languages."""
    settings = load_settings()
    pool = load_question_pool(settings.questions.pool_size)

    assert len(pool) == settings.questions.pool_size
    assert len({question.id for question in pool}) == len(pool)
    assert pool[0].id == "q01"
    assert all(question.text_en and question.text_it for question in pool)


def test_question_pool_from_folder(tmp_path: Path) -> None:
    """A pool in another folder is read in the order of the English file."""
    directory = write_questions(tmp_path, two_questions("en"), two_questions("it"))

    pool = load_question_pool(2, directory)

    assert [question.id for question in pool] == ["q01", "q02"]
    assert pool[1].text_it == "Second question in it?"


def test_question_pool_size_must_match_settings(tmp_path: Path) -> None:
    """A pool whose size differs from questions.pool_size is refused."""
    directory = write_questions(tmp_path, two_questions("en"), two_questions("it"))

    with pytest.raises(ConfigError, match="pool_size"):
        load_question_pool(3, directory)


def test_question_pool_checked_by_the_domain(tmp_path: Path) -> None:
    """Different ids in the two languages fail the checks of the domain."""
    italian = [*two_questions("it")[:1], {"id": "q03", "text": "Terza domanda?"}]
    directory = write_questions(tmp_path, two_questions("en"), italian)

    with pytest.raises(ConfigError, match="question pool"):
        load_question_pool(2, directory)


@pytest.mark.parametrize(
    "english",
    [
        {"id": "q01", "text": "Not a list?"},
        ["not a mapping"],
        [{"id": 1, "text": "Numeric id?"}],
        [{"id": "q01", "text": None}],
    ],
)
def test_malformed_question_file_refused(tmp_path: Path, english: object) -> None:
    """A question file that is not a list of string mappings is refused."""
    directory = write_questions(tmp_path, english, two_questions("it"))

    with pytest.raises(ConfigError):
        load_question_pool(2, directory)


def test_missing_question_file_refused(tmp_path: Path) -> None:
    """A folder without the question files is refused with a configuration error."""
    with pytest.raises(ConfigError, match="Cannot read"):
        load_question_pool(2, tmp_path)


def test_unparsable_question_file_refused(tmp_path: Path) -> None:
    """A question file with invalid YAML is refused with a configuration error."""
    directory = write_questions(tmp_path, two_questions("en"), two_questions("it"))
    (directory / "it.yaml").write_text("- id: [unclosed", encoding="utf-8")

    with pytest.raises(ConfigError, match="Cannot parse"):
        load_question_pool(2, directory)
