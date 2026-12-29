"""Tests for the recording tool, with a scripted operator and synthetic audio."""

from __future__ import annotations

import io
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
import yaml
from record import (
    BUCKET,
    QUESTIONS_DIR,
    CaptureError,
    RecordingError,
    Samples,
    Session,
    SoundDeviceAudio,
    SupabaseUploader,
    Take,
    TakeKind,
    UploadError,
    check_participant_code,
    is_clipped,
    load_questions,
    main,
    object_path,
    parse_args,
    plan_session,
    random_digits,
    session_dir,
    uploader_from_env,
)

from sesame.config import DEFAULT_CONFIG_PATH, Settings, load_settings
from sesame.domain.models import Question
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, tone

SAMPLE_RATE_HZ = DEFAULT_SAMPLE_RATE_HZ
TONE_HZ = 440.0
TONE_S = 0.5
PCM16_MAX = 32767


@pytest.fixture
def settings() -> Settings:
    """Return the default settings, whatever SESAME_CONFIG says."""
    return load_settings(DEFAULT_CONFIG_PATH)


@pytest.fixture
def pool_ids() -> list[str]:
    """Return the first five question ids of the real pool."""
    entries = yaml.safe_load((QUESTIONS_DIR / "en.yaml").read_text("utf-8"))
    return [entry["id"] for entry in entries[:5]]


@pytest.fixture
def questions(pool_ids: list[str]) -> list[Question]:
    """Return five questions of the real pool."""
    return load_questions(pool_ids)


def _pcm16(samples: np.ndarray) -> Samples:
    """Turn float samples in [-1, 1] into 16-bit integers."""
    return np.round(samples * PCM16_MAX).astype(np.int16)


class FakeAudio:
    """Returns a synthetic tone for every recording and counts playbacks."""

    def __init__(self) -> None:
        """Start with nothing recorded or played."""
        self.recordings = 0
        self.playbacks = 0
        self.clip: Samples = _pcm16(tone(TONE_HZ, TONE_S))

    def record(
        self,
        time_limit_s: float,
        stop: threading.Event,
        sample_rate_hz: int,
        on_start: Callable[[], None],
    ) -> Samples:
        """Wait for the operator to stop, then return the tone."""
        on_start()
        stop.wait(time_limit_s)
        self.recordings += 1
        return self.clip

    def play(self, samples: Samples, sample_rate_hz: int) -> None:
        """Count the playback."""
        self.playbacks += 1


class FakeUploader:
    """Keeps uploaded clips in memory, failing for the paths it is told to."""

    def __init__(self, failing: frozenset[str] = frozenset()) -> None:
        """Start empty."""
        self.objects: dict[str, bytes] = {}
        self.failing = failing

    def upload(self, object_path: str, data: bytes) -> None:
        """Store the clip or fail."""
        if object_path in self.failing:
            raise UploadError(f"upload of {object_path} refused with status 500")
        self.objects[object_path] = data


class Operator:
    """Answers the prompts with a fixed script, in order."""

    def __init__(self, answers: list[str]) -> None:
        """Keep the answers."""
        self._answers: Iterator[str] = iter(answers)
        self.lines: list[str] = []

    def ask(self, prompt: str) -> str:
        """Return the next scripted answer."""
        return next(self._answers)

    def say(self, line: str) -> None:
        """Keep what the tool shows."""
        self.lines.append(line)


def _session(
    folder: Path, audio: FakeAudio, uploader: FakeUploader | None, operator: Operator
) -> Session:
    """Build a session of participant P01 in s1."""
    return Session(
        audio, uploader, SAMPLE_RATE_HZ, folder, "P01", "s1", ask=operator.ask, say=operator.say
    )


def _take(filename: str = "name_01.flac") -> Take:
    """Return a short take."""
    return Take(TakeKind.NAME, filename, "Say the name and surname.", 5.0)


def _digits_take(digits: str, filename: str = "digits_01.flac") -> Take:
    """Return a short digits take showing the given digits."""
    return Take(TakeKind.DIGITS, filename, f"Read the digits: {digits}", 5.0, digits=digits)


# Each kept take needs: Enter to start, Enter to stop, then "k".
KEEP = ["", "", "k"]


def test_participant_code_must_be_anonymous() -> None:
    """Accept PXX codes and refuse anything that could be a name."""
    assert check_participant_code("P07") == "P07"
    for code in ("Mario", "p01", "P1", "P001", ""):
        with pytest.raises(RecordingError):
            check_participant_code(code)


def test_refuses_to_start_without_consent() -> None:
    """Stop with a usage error when --consent-confirmed is missing."""
    with pytest.raises(SystemExit):
        parse_args(["--participant", "P01", "--session", "s1", "--upload-only"])


def test_refuses_to_start_without_participant_code() -> None:
    """Stop when the participant code is missing or not anonymous."""
    with pytest.raises(SystemExit):
        parse_args(["--session", "s1", "--consent-confirmed", "--upload-only"])
    with pytest.raises(SystemExit):
        parse_args(["--participant", "Mario", "--session", "s1", "--consent-confirmed"])


def test_recording_needs_questions_and_duress() -> None:
    """Stop when the assigned questions are missing for a recording."""
    with pytest.raises(SystemExit):
        parse_args(["--participant", "P01", "--session", "s1", "--consent-confirmed"])


def test_parse_args_accepts_a_full_command() -> None:
    """Read every option of a recording."""
    args = parse_args(
        [
            "--participant",
            "P01",
            "--session",
            "s2",
            "--consent-confirmed",
            "--questions",
            "q01,q02,q03,q04,q05",
            "--duress-question",
            "q03",
            "--language",
            "it",
            "--no-upload",
        ]
    )
    assert args.participant == "P01"
    assert args.session == "s2"
    assert args.language == "it"
    assert args.no_upload


def test_load_questions_keeps_order_and_refuses_unknown(pool_ids: list[str]) -> None:
    """Return the questions in the given order and refuse ids outside the pool."""
    reversed_ids = list(reversed(pool_ids))
    assert [question.id for question in load_questions(reversed_ids)] == reversed_ids
    with pytest.raises(RecordingError):
        load_questions(["not_a_question"])


def test_plan_of_first_session(questions: list[Question], settings: Settings) -> None:
    """Plan 5 names, 2 calm takes per question, 1 duress take and 5 digit strings."""
    duress = questions[2].id
    takes = plan_session("s1", questions, duress, "en", settings, draw_digits=lambda n: "1" * n)
    kinds = [take.kind for take in takes]
    assert kinds.count(TakeKind.NAME) == 5
    assert kinds.count(TakeKind.CALM) == 10
    assert kinds.count(TakeKind.DURESS) == 1
    assert kinds.count(TakeKind.STRESS) == 0
    assert kinds.count(TakeKind.DIGITS) == 5
    names = [take.filename for take in takes]
    assert names[0] == "name_01.flac"
    assert f"{questions[0].id}_calm_02.flac" in names
    assert f"{duress}_duress_01.flac" in names
    assert names[-1] == "digits_05.flac"
    assert len(set(names)) == len(names)
    digits = takes[-1]
    assert digits.prompt.endswith("1" * settings.challenge.digits)
    assert digits.time_limit_s == settings.challenge.timeout_s
    assert digits.countdown
    assert digits.digits == "1" * settings.challenge.digits
    assert all(take.digits is None for take in takes if take.kind is not TakeKind.DIGITS)
    assert takes[0].time_limit_s == settings.audio.max_clip_s
    assert questions[0].text_en in takes[5].prompt


def test_plan_of_second_session(questions: list[Question], settings: Settings) -> None:
    """Plan 3 names, 1 calm take per question, duress, 2 stress takes and 5 digit strings."""
    takes = plan_session("s2", questions, questions[0].id, "it", settings)
    kinds = [take.kind for take in takes]
    assert kinds.count(TakeKind.NAME) == 3
    assert kinds.count(TakeKind.CALM) == 5
    assert kinds.count(TakeKind.DURESS) == 1
    assert kinds.count(TakeKind.STRESS) == 2
    assert kinds.count(TakeKind.DIGITS) == 5
    assert questions[0].text_it in takes[3].prompt
    stress = [take for take in takes if take.kind is TakeKind.STRESS]
    assert all(take.countdown for take in stress)
    skipped = plan_session("s2", questions, questions[0].id, "en", settings, include_stress=False)
    assert TakeKind.STRESS not in [take.kind for take in skipped]


def test_plan_refuses_a_wrong_setup(questions: list[Question], settings: Settings) -> None:
    """Refuse an unknown session, a wrong number of questions or a foreign duress question."""
    duress = questions[0].id
    with pytest.raises(RecordingError):
        plan_session("s3", questions, duress, "en", settings)
    with pytest.raises(RecordingError):
        plan_session("s1", questions[:4], duress, "en", settings)
    with pytest.raises(RecordingError):
        plan_session("s1", [*questions[:4], questions[0]], duress, "en", settings)
    with pytest.raises(RecordingError):
        plan_session("s1", questions, "q_other", "en", settings)


def test_random_digits(settings: Settings) -> None:
    """Draw the number of digits of the challenge settings, separated by spaces."""
    digits = random_digits(settings.challenge.digits).split(" ")
    assert len(digits) == settings.challenge.digits
    assert all(len(digit) == 1 and digit.isdigit() for digit in digits)


def test_paths_follow_the_storage_layout(tmp_path: Path) -> None:
    """Mirror <participant_code>/<session>/ locally and in the bucket."""
    assert object_path("P01", "s2", "name_01.flac") == "P01/s2/name_01.flac"
    assert session_dir(tmp_path, "P01", "s2") == tmp_path / "recordings" / "P01" / "s2"


def test_is_clipped() -> None:
    """Flag clips that reach full scale only."""
    clip = _pcm16(tone(TONE_HZ, TONE_S))
    assert not is_clipped(clip)
    assert is_clipped(np.append(clip, np.int16(PCM16_MAX)))
    assert not is_clipped(np.zeros(0, dtype=np.int16))


def test_session_saves_flac_and_uploads(tmp_path: Path) -> None:
    """Save each kept take as 16 kHz mono FLAC and upload it to the same relative path."""
    audio, uploader = FakeAudio(), FakeUploader()
    operator = Operator(KEEP * 2)
    failed = _session(tmp_path, audio, uploader, operator).run(
        [_take("name_01.flac"), _take("name_02.flac")]
    )
    assert failed == []
    for filename in ("name_01.flac", "name_02.flac"):
        data, rate = sf.read(tmp_path / filename, dtype="int16")
        assert rate == SAMPLE_RATE_HZ
        assert data.ndim == 1
        np.testing.assert_array_equal(data, audio.clip)
        assert uploader.objects[f"P01/s1/{filename}"] == (tmp_path / filename).read_bytes()
    assert audio.playbacks == 2


def test_session_allows_retake_and_replay(tmp_path: Path) -> None:
    """Record again after a retake and play again on request."""
    audio = FakeAudio()
    operator = Operator(["", "", "r", "", "", "p", "x", "k"])
    _session(tmp_path, audio, None, operator).run([_take()])
    assert audio.recordings == 2
    assert audio.playbacks == 3
    assert (tmp_path / "name_01.flac").is_file()


def test_session_keeps_clip_when_upload_fails(tmp_path: Path) -> None:
    """Report a failed upload and keep the clip locally."""
    uploader = FakeUploader(failing=frozenset({"P01/s1/name_01.flac"}))
    failed = _session(tmp_path, FakeAudio(), uploader, Operator(KEEP)).run([_take()])
    assert failed == ["name_01.flac"]
    assert (tmp_path / "name_01.flac").is_file()


def test_session_skips_saved_takes_and_uploads_them_later(tmp_path: Path) -> None:
    """Resume without recording saved takes, then upload them with upload_saved."""
    (tmp_path / "name_01.flac").write_bytes(b"saved")
    audio, uploader = FakeAudio(), FakeUploader()
    session = _session(tmp_path, audio, uploader, Operator([]))
    assert session.run([_take()]) == []
    assert audio.recordings == 0
    assert uploader.objects == {}
    assert session.upload_saved() == []
    assert uploader.objects == {"P01/s1/name_01.flac": b"saved"}


def test_planned_digits_match_the_prompt(questions: list[Question], settings: Settings) -> None:
    """Keep in each digits take the same random string that its prompt shows."""
    takes = plan_session("s1", questions, questions[0].id, "en", settings)
    for take in takes:
        if take.kind is TakeKind.DIGITS:
            assert take.prompt == f"Read the digits: {take.digits}"


def test_session_saves_shown_digits_only_locally(tmp_path: Path) -> None:
    """Write the digits next to each kept digits clip and never upload or report them."""
    uploader = FakeUploader()
    # The first digits take is recorded twice: the same digits are shown again.
    operator = Operator([*KEEP, "", "", "r", *KEEP, *KEEP])
    session = _session(tmp_path, FakeAudio(), uploader, operator)
    first = _digits_take("4 8 1 9 2 6", "digits_01.flac")
    second = _digits_take("0 0 7 3 5 1", "digits_02.flac")
    assert session.run([_take(), first, second]) == []
    assert (tmp_path / "digits_01.txt").read_text("utf-8") == "4 8 1 9 2 6"
    assert (tmp_path / "digits_02.txt").read_text("utf-8") == "0 0 7 3 5 1"
    assert not (tmp_path / "name_01.txt").exists()
    clips = {"P01/s1/name_01.flac", "P01/s1/digits_01.flac", "P01/s1/digits_02.flac"}
    assert set(uploader.objects) == clips
    uploader.objects.clear()
    assert session.upload_saved() == []
    assert set(uploader.objects) == clips
    prompts = {first.prompt, second.prompt}
    others = [line for line in operator.lines if line not in prompts]
    assert not any(shown in line for shown in ("4 8 1 9 2 6", "0 0 7 3 5 1") for line in others)


def test_digits_are_saved_before_the_clip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Find the digits already on disk when saving the clip is interrupted."""

    def interrupt(path: Path, data: bytes) -> int:
        raise KeyboardInterrupt

    monkeypatch.setattr(Path, "write_bytes", interrupt)
    session = _session(tmp_path, FakeAudio(), None, Operator(KEEP))
    with pytest.raises(KeyboardInterrupt):
        session.run([_digits_take("4 8 1 9 2 6")])
    assert (tmp_path / "digits_01.txt").read_text("utf-8") == "4 8 1 9 2 6"
    assert not (tmp_path / "digits_01.flac").exists()


def test_resume_keeps_digits_until_the_clip_is_deleted(tmp_path: Path) -> None:
    """Leave the digits of a saved clip alone and replace them when it is recorded again."""
    _session(tmp_path, FakeAudio(), None, Operator(KEEP)).run([_digits_take("4 8 1 9 2 6")])
    text_file = tmp_path / "digits_01.txt"
    # A resumed session draws new digits for every take, saved ones included.
    resumed = _digits_take("0 0 7 3 5 1")
    _session(tmp_path, FakeAudio(), None, Operator([])).run([resumed])
    assert text_file.read_text("utf-8") == "4 8 1 9 2 6"
    (tmp_path / "digits_01.flac").unlink()
    _session(tmp_path, FakeAudio(), None, Operator(KEEP)).run([resumed])
    assert text_file.read_text("utf-8") == "0 0 7 3 5 1"


class _Response:
    """Minimal context manager returned by the patched urlopen."""

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_supabase_uploader_request(monkeypatch: pytest.MonkeyPatch) -> None:
    """Post the FLAC file to the Storage API with the service role key and upsert."""
    sent: list[urllib.request.Request] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> _Response:
        sent.append(request)
        return _Response()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    SupabaseUploader("https://example.supabase.co/", "secret-key").upload(
        "P01/s1/name_01.flac", b"flac"
    )
    request = sent[0]
    assert request.full_url == (
        f"https://example.supabase.co/storage/v1/object/{BUCKET}/P01/s1/name_01.flac"
    )
    assert request.get_method() == "POST"
    assert request.data == b"flac"
    assert request.get_header("Authorization") == "Bearer secret-key"
    assert request.get_header("Content-type") == "audio/flac"
    assert request.get_header("X-upsert") == "true"


def test_supabase_uploader_error_hides_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Raise UploadError on a refused upload without showing the key."""

    def refuse(request: urllib.request.Request, timeout: float) -> _Response:
        raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", None, io.BytesIO())  # type: ignore[arg-type]

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    with pytest.raises(UploadError) as error:
        SupabaseUploader("https://example.supabase.co", "secret-key").upload("P01/s1/a.flac", b"")
    assert "403" in str(error.value)
    assert "secret-key" not in str(error.value)


def test_uploader_needs_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse to upload without the Supabase address and key."""
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    with pytest.raises(RecordingError):
        uploader_from_env()
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "secret-key")
    assert isinstance(uploader_from_env(), SupabaseUploader)


def test_main_upload_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Upload the clips saved in the data folder and report success."""
    folder = tmp_path / "recordings" / "P02" / "s1"
    folder.mkdir(parents=True)
    (folder / "name_01.flac").write_bytes(b"flac")
    sent: list[str] = []

    def fake_urlopen(request: urllib.request.Request, timeout: float) -> _Response:
        sent.append(request.full_url)
        return _Response()

    monkeypatch.delenv("SESAME_CONFIG", raising=False)
    monkeypatch.setenv("SESAME_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "secret-key")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    code = main(["--participant", "P02", "--session", "s1", "--consent-confirmed", "--upload-only"])
    assert code == 0
    assert sent == [f"https://example.supabase.co/storage/v1/object/{BUCKET}/P02/s1/name_01.flac"]


# Stands in for the `sounddevice` module in the child process: the "microphone" sends blocks of
# the value 7, and stopping or closing the stream hangs, as it can on macOS.
FAKE_SOUNDDEVICE = """
import sys, threading, time, types
import numpy as np

class InputStream:
    def __init__(self, samplerate, channels, dtype, callback):
        self.callback = callback
    def start(self):
        if {fail_to_open}:
            raise RuntimeError("no input device")
        threading.Thread(target=self.feed, daemon=True).start()
    def feed(self):
        while True:
            self.callback(np.full((160, 1), 7, dtype=np.int16), 160, None, None)
            time.sleep(0.01)
    def stop(self):
        time.sleep(60)
    close = stop

sys.modules["sounddevice"] = types.SimpleNamespace(InputStream=InputStream)
sys.path.insert(0, {folder!r})
from record import capture_worker
capture_worker(int(sys.argv[1]))
"""
HANGS_AFTER_STOP = "import sys, time; sys.stdout.write('R'); sys.stdout.flush(); time.sleep(60)"
HANGS_BEFORE_START = "import time; time.sleep(60)"
DIES_WHILE_RECORDING = "import sys; sys.stdout.write('R')"
DIES_BEFORE_START = "raise SystemExit(1)"
SHORT_TIMEOUT_S = 0.5


def _worker(fail_to_open: bool = False) -> list[str]:
    """Return the command of the real child process with the fake microphone."""
    folder = str(QUESTIONS_DIR.parents[2] / "experiments")
    return [
        sys.executable,
        "-c",
        FAKE_SOUNDDEVICE.format(fail_to_open=fail_to_open, folder=folder),
    ]


@pytest.fixture
def children(monkeypatch: pytest.MonkeyPatch) -> list[subprocess.Popen[bytes]]:
    """Return the child processes started during the test."""
    started: list[subprocess.Popen[bytes]] = []
    popen = subprocess.Popen

    def tracked(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        child = popen(*args, **kwargs)  # type: ignore[call-overload]
        started.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", tracked)
    return started


def test_capture_returns_samples_without_stopping_the_stream(
    children: list[subprocess.Popen[bytes]],
) -> None:
    """Record until the stop even if stopping the stream would hang."""
    stop = threading.Event()
    timers: list[threading.Timer] = []

    def on_start() -> None:
        timers.append(threading.Timer(0.3, stop.set))
        timers[0].start()

    samples = SoundDeviceAudio(_worker()).record(30.0, stop, SAMPLE_RATE_HZ, on_start)
    assert len(timers) == 1
    assert samples.dtype == np.int16
    assert samples.size > 0
    assert set(samples.tolist()) == {7}
    assert children[0].returncode is not None


def test_capture_ends_at_the_time_limit() -> None:
    """Stop by itself at the time limit and never return a longer clip."""
    limit_s = 0.3
    samples = SoundDeviceAudio(_worker()).record(
        limit_s, threading.Event(), SAMPLE_RATE_HZ, lambda: None
    )
    assert 0 < samples.size <= round(limit_s * SAMPLE_RATE_HZ)


def test_capture_reports_why_the_microphone_does_not_open() -> None:
    """Pass the message of the audio library on and never announce the start."""
    started = threading.Event()
    with pytest.raises(CaptureError, match="no input device"):
        SoundDeviceAudio(_worker(fail_to_open=True)).record(
            1.0, threading.Event(), SAMPLE_RATE_HZ, started.set
        )
    assert not started.is_set()


@pytest.mark.parametrize(
    ("script", "message"),
    [
        (HANGS_AFTER_STOP, "did not answer after the stop"),
        (HANGS_BEFORE_START, "did not open in time"),
        (DIES_WHILE_RECORDING, "ended before sending the clip"),
        (DIES_BEFORE_START, "ended before opening the microphone"),
    ],
)
def test_capture_kills_a_child_that_hangs_or_fails(
    children: list[subprocess.Popen[bytes]], script: str, message: str
) -> None:
    """Raise a clear error in a fixed time and leave no process running."""
    stop = threading.Event()
    # Only the child that must miss the start gets a short wait: starting Python can be slow.
    start_timeout_s = SHORT_TIMEOUT_S if script == HANGS_BEFORE_START else 20.0
    audio = SoundDeviceAudio(
        [sys.executable, "-c", script],
        start_timeout_s=start_timeout_s,
        stop_timeout_s=SHORT_TIMEOUT_S,
    )
    with pytest.raises(CaptureError, match=message):
        audio.record(0.2, stop, SAMPLE_RATE_HZ, lambda: None)
    assert children[0].returncode is not None


class FailingOnceAudio(FakeAudio):
    """Fails the first recording, before or after the microphone opens."""

    def __init__(self, after_start: bool) -> None:
        """Choose when the first recording fails."""
        super().__init__()
        self._after_start = after_start
        self._failed = False

    def record(
        self,
        time_limit_s: float,
        stop: threading.Event,
        sample_rate_hz: int,
        on_start: Callable[[], None],
    ) -> Samples:
        """Fail once, then behave like the fake."""
        if self._failed:
            return super().record(time_limit_s, stop, sample_rate_hz, on_start)
        self._failed = True
        if self._after_start:
            on_start()
            stop.wait(time_limit_s)
        raise CaptureError("the microphone did not answer")


@pytest.mark.parametrize("after_start", [False, True])
def test_session_offers_a_failed_take_again(tmp_path: Path, after_start: bool) -> None:
    """Record the same take again after a failure, leaving the kept clips untouched."""
    (tmp_path / "name_01.flac").write_bytes(b"saved")
    audio = FailingOnceAudio(after_start)
    # Enter to start the failed attempt and, only if it had started, Enter to stop it.
    failed_attempt = ["", ""] if after_start else [""]
    operator = Operator(failed_attempt + KEEP)
    _session(tmp_path, audio, None, operator).run([_take("name_01.flac"), _take("name_02.flac")])
    assert (tmp_path / "name_01.flac").read_bytes() == b"saved"
    assert (tmp_path / "name_02.flac").is_file()
    assert audio.recordings == 1
    assert any("record this take again" in line for line in operator.lines)
    assert sum(line.startswith("Recording, press Enter") for line in operator.lines) == (
        2 if after_start else 1
    )
