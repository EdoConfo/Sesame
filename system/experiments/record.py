"""Guide a recording session of the data collection and upload the clips.

The tool follows `docs/recording_protocol.md`: it shows each phrase of the session (name and
surname, answers to the assigned questions, random digit strings), records it at the sample rate
of the backend settings in mono, plays it back and lets the operator keep it or record it again.
Kept clips are saved as FLAC in `<data_dir>/recordings/<participant_code>/<session>/` and uploaded
to the same relative path in the private `recordings` bucket of Supabase Storage. The digits shown
for each kept digits clip are saved next to it as text, only on this computer.

Run it from `system/backend/` so that the settings and the experiments libraries are available:

    uv run --env-file ../../.env python ../experiments/record.py --participant P01 \
        --session s1 --language en --questions q03,q11,q17,q24,q40 --duress-question q17 \
        --consent-confirmed
"""

from __future__ import annotations

import argparse
import atexit
import io
import os
import queue
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import IO, Final, NoReturn, Protocol

import numpy as np
import yaml
from numpy.typing import NDArray

from sesame.config import DEFAULT_CONFIG_PATH, Language, Settings, load_settings
from sesame.domain.models import Question
from sesame.domain.questions import pool_from_dicts

# Participant codes are anonymous and sequential (protocol, section 1).
PARTICIPANT_CODE_PATTERN: Final = re.compile(r"P\d{2}")
SESSIONS: Final = ("s1", "s2")
LANGUAGES: Final[tuple[Language, ...]] = ("en", "it")

# Takes per session from the protocol, section 3.
NAME_TAKES: Final = {"s1": 5, "s2": 3}
CALM_TAKES: Final = {"s1": 2, "s2": 1}
DURESS_TAKES: Final = 1
DIGIT_STRINGS: Final = 5
QUESTIONS_PER_PARTICIPANT: Final = 5
# The simulated stress takes are recorded only in s2, on two of the assigned questions, under a
# short visible countdown (protocol, section 3).
STRESS_SESSION: Final = "s2"
STRESS_QUESTIONS: Final = 2
STRESS_TIME_LIMIT_S: Final = 5.0

BUCKET: Final = "recordings"
SUPABASE_URL_ENV_VAR: Final = "SUPABASE_URL"
SUPABASE_KEY_ENV_VAR: Final = "SUPABASE_SERVICE_ROLE_KEY"
FLAC_MIME_TYPE: Final = "audio/flac"
UPLOAD_TIMEOUT_S: Final = 60.0
# How often the countdown of a timed take is refreshed, in seconds.
COUNTDOWN_STEP_S: Final = 1.0
# How often the tool checks whether the microphone has opened, in seconds.
START_STEP_S: Final = 0.05
# Takes are recorded in a child process that runs this file with this argument (see
# `capture_worker`). It answers with one status byte, then with the samples or an error message.
CAPTURE_ARGUMENT: Final = "--capture-worker"
CAPTURE_READY: Final = b"R"
CAPTURE_ERROR: Final = b"E"
# The samples follow their size in bytes, so an answer cut short is noticed.
CAPTURE_SIZE_BYTES: Final = 8
# Longest wait for the microphone to open and for the samples after the stop, in seconds.
CAPTURE_START_TIMEOUT_S: Final = 20.0
CAPTURE_STOP_TIMEOUT_S: Final = 5.0
# How often the tool checks that the child process is still alive, in seconds.
CAPTURE_POLL_S: Final = 0.1
QUESTIONS_DIR: Final = DEFAULT_CONFIG_PATH.parent / "questions"

Samples = NDArray[np.int16]
DESCRIPTION: Final = "Guide a recording session of the data collection and upload the clips."


class RecordingError(Exception):
    """Raised when a session cannot be planned, recorded, saved or uploaded."""


class UploadError(RecordingError):
    """Raised when a clip cannot be uploaded to the bucket."""


class CaptureError(RecordingError):
    """Raised when a take cannot be recorded; the same take can be tried again."""


class TakeKind(StrEnum):
    """Kind of phrase spoken in a take."""

    NAME = "name"
    CALM = "calm"
    DURESS = "duress"
    STRESS = "stress"
    DIGITS = "digits"


@dataclass(frozen=True, slots=True)
class Take:
    """One clip to record in a session.

    Attributes:
        kind: Kind of phrase spoken.
        filename: Name of the FLAC file, e.g. `name_01.flac`.
        prompt: Text shown to the participant before recording.
        time_limit_s: Longest recording allowed, in seconds.
        countdown: Whether the remaining time is shown while recording.
        digits: Digits shown to the participant, separated by spaces, or None for other phrases.
    """

    kind: TakeKind
    filename: str
    prompt: str
    time_limit_s: float
    countdown: bool = False
    digits: str | None = None


class AudioDevice(Protocol):
    """Records from the default microphone and plays clips on the default output."""

    def record(
        self,
        time_limit_s: float,
        stop: threading.Event,
        sample_rate_hz: int,
        on_start: Callable[[], None],
    ) -> Samples:
        """Record mono 16-bit audio until `stop` is set or the time limit is reached.

        Args:
            time_limit_s: Longest recording, in seconds.
            stop: Set by the caller to end the recording early.
            sample_rate_hz: Sample rate, in Hz.
            on_start: Called once, when the microphone is open and the time limit starts.

        Returns:
            The recorded samples, one channel.

        Raises:
            CaptureError: If the take cannot be recorded.
        """
        ...

    def play(self, samples: Samples, sample_rate_hz: int) -> None:
        """Play a clip and return when it has finished.

        Args:
            samples: Mono 16-bit samples.
            sample_rate_hz: Sample rate, in Hz.
        """
        ...


class Uploader(Protocol):
    """Stores a clip in the private bucket."""

    def upload(self, object_path: str, data: bytes) -> None:
        """Upload a FLAC file, replacing any object with the same path.

        Args:
            object_path: Path inside the bucket, `<participant_code>/<session>/<file>`.
            data: Content of the FLAC file.

        Raises:
            UploadError: If the upload fails.
        """
        ...


class SoundDeviceAudio:
    """Audio device backed by the `sounddevice` library.

    Each take is recorded in a child process. On macOS stopping an input stream can deadlock
    inside PortAudio and CoreAudio, and no Python code can recover from it: the child ends without
    stopping the stream, and can be killed if it hangs.
    """

    def __init__(
        self,
        command: Sequence[str] | None = None,
        start_timeout_s: float = CAPTURE_START_TIMEOUT_S,
        stop_timeout_s: float = CAPTURE_STOP_TIMEOUT_S,
    ) -> None:
        """Keep how the child process is started.

        Args:
            command: Command running `capture_worker`, to which the sample rate is added; None
                runs this file.
            start_timeout_s: Longest wait for the microphone to open, in seconds.
            stop_timeout_s: Longest wait for the samples after the stop, in seconds.
        """
        self._command = (
            [sys.executable, str(Path(__file__).resolve()), CAPTURE_ARGUMENT]
            if command is None
            else list(command)
        )
        self._start_timeout_s = start_timeout_s
        self._stop_timeout_s = stop_timeout_s

    def record(
        self,
        time_limit_s: float,
        stop: threading.Event,
        sample_rate_hz: int,
        on_start: Callable[[], None],
    ) -> Samples:
        """Record mono 16-bit audio until `stop` is set or the time limit is reached.

        Args:
            time_limit_s: Longest recording, in seconds.
            stop: Set by the caller to end the recording early.
            sample_rate_hz: Sample rate, in Hz.
            on_start: Called once, when the microphone is open and the time limit starts.

        Returns:
            The recorded samples, one channel.

        Raises:
            CaptureError: If the take cannot be recorded.
        """
        # A pipe as standard input keeps the child away from the keyboard, and closing it is the
        # stop signal. It also closes if the tool dies, so the child never outlives it.
        child = subprocess.Popen(
            [*self._command, str(sample_rate_hz)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        # Ctrl+C ends the tool while this runs in a daemon thread, whose `finally` is skipped.
        atexit.register(child.kill)
        try:
            return self._capture(child, time_limit_s, stop, sample_rate_hz, on_start)
        finally:
            child.kill()
            child.wait()
            atexit.unregister(child.kill)

    def _capture(
        self,
        child: subprocess.Popen[bytes],
        time_limit_s: float,
        stop: threading.Event,
        sample_rate_hz: int,
        on_start: Callable[[], None],
    ) -> Samples:
        """Drive the child process through one take.

        Args:
            child: The process running `capture_worker`.
            time_limit_s: Longest recording, in seconds.
            stop: Set by the caller to end the recording early.
            sample_rate_hz: Sample rate, in Hz.
            on_start: Called once, when the microphone is open.

        Returns:
            The recorded samples, one channel.

        Raises:
            CaptureError: If the child fails or does not answer in time.
        """
        assert child.stdin is not None and child.stdout is not None
        answers: queue.Queue[bytes] = queue.Queue()
        # Pipes have no read timeout on Windows, so a thread reads and the queue has the timeout.
        reader = threading.Thread(target=_read_answers, args=(child.stdout, answers), daemon=True)
        reader.start()
        try:
            status = answers.get(timeout=self._start_timeout_s)
        except queue.Empty as error:
            raise CaptureError("the microphone did not open in time") from error
        if status == CAPTURE_ERROR:
            message = answers.get(timeout=self._stop_timeout_s).decode("utf-8", "replace")
            raise CaptureError(f"the microphone cannot be opened: {message}")
        if status != CAPTURE_READY:
            raise CaptureError("the recording process ended before opening the microphone")

        on_start()
        deadline = time.monotonic() + time_limit_s
        while (left := deadline - time.monotonic()) > 0 and child.poll() is None:
            if stop.wait(min(left, CAPTURE_POLL_S)):
                break
        child.stdin.close()
        try:
            answer = answers.get(timeout=self._stop_timeout_s)
        except queue.Empty as error:
            raise CaptureError("the microphone did not answer after the stop") from error
        size = int.from_bytes(answer[:CAPTURE_SIZE_BYTES], "little")
        data = answer[CAPTURE_SIZE_BYTES:]
        if len(answer) < CAPTURE_SIZE_BYTES or len(data) != size:
            raise CaptureError("the recording process ended before sending the clip")
        # The recording can run past the limit by a few milliseconds: cut it to the limit.
        return np.frombuffer(data, dtype=np.int16)[: round(time_limit_s * sample_rate_hz)]

    def play(self, samples: Samples, sample_rate_hz: int) -> None:
        """Play a clip and return when it has finished.

        Args:
            samples: Mono 16-bit samples.
            sample_rate_hz: Sample rate, in Hz.
        """
        import sounddevice as sd

        sd.play(samples, sample_rate_hz)
        sd.wait()


def _read_answers(stream: IO[bytes], answers: queue.Queue[bytes]) -> None:
    """Pass on what the child process sends: the status byte, then everything else.

    Args:
        stream: Standard output of the child process.
        answers: Receives the two parts; they are empty if the child ended early.
    """
    answers.put(stream.read(1))
    answers.put(stream.read())


def capture_worker(sample_rate_hz: int) -> NoReturn:
    """Record from the default microphone until standard input closes, then end the process.

    Runs in the child process of `SoundDeviceAudio`. It writes `CAPTURE_READY` once audio is
    arriving, then the size of the samples and the samples as mono 16-bit audio; or
    `CAPTURE_ERROR` and a message if the microphone cannot be opened.

    Args:
        sample_rate_hz: Sample rate, in Hz.
    """
    # Ctrl+C reaches the child too: the tool decides when it ends.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    output = sys.stdout.buffer
    blocks: list[Samples] = []
    started = threading.Event()

    def collect(indata: Samples, frames: int, time_info: object, status: object) -> None:
        blocks.append(indata[:, 0].copy())
        started.set()

    try:
        import sounddevice as sd

        stream = sd.InputStream(
            samplerate=sample_rate_hz, channels=1, dtype="int16", callback=collect
        )
        stream.start()
    except Exception as error:  # Any failure must reach the operator, whatever the library raises.
        output.write(CAPTURE_ERROR + str(error).encode("utf-8"))
        output.flush()
        os._exit(1)
    started.wait()
    output.write(CAPTURE_READY)
    output.flush()
    sys.stdin.buffer.read()
    data = np.concatenate(list(blocks)).tobytes()
    output.write(len(data).to_bytes(CAPTURE_SIZE_BYTES, "little") + data)
    output.flush()
    # Stopping or closing the stream can deadlock on macOS, and a normal exit does both: end here
    # and let the system release the microphone.
    os._exit(0)


class SupabaseUploader:
    """Uploads clips to Supabase Storage through its REST API with the service role key."""

    def __init__(self, url: str, key: str, bucket: str = BUCKET) -> None:
        """Keep the project address and key.

        Args:
            url: Address of the Supabase project, e.g. `https://xyz.supabase.co`.
            key: Service role key; it is never logged or shown.
            bucket: Name of the bucket.
        """
        self._base = url.rstrip("/")
        self._key = key
        self._bucket = bucket

    def object_url(self, object_path: str) -> str:
        """Return the Storage address of an object.

        Args:
            object_path: Path inside the bucket.

        Returns:
            The address the file is sent to.
        """
        quoted = urllib.parse.quote(object_path)
        return f"{self._base}/storage/v1/object/{self._bucket}/{quoted}"

    def upload(self, object_path: str, data: bytes) -> None:
        """Upload a FLAC file, replacing any object with the same path.

        Args:
            object_path: Path inside the bucket, `<participant_code>/<session>/<file>`.
            data: Content of the FLAC file.

        Raises:
            UploadError: If the upload fails.
        """
        request = urllib.request.Request(
            self.object_url(object_path),
            data=data,
            method="POST",
            headers={
                "Authorization": f"Bearer {self._key}",
                "apikey": self._key,
                "Content-Type": FLAC_MIME_TYPE,
                # A retake of a clip that was already uploaded replaces it.
                "x-upsert": "true",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=UPLOAD_TIMEOUT_S):
                pass
        except urllib.error.HTTPError as error:
            raise UploadError(
                f"upload of {object_path} refused with status {error.code}"
            ) from error
        except (urllib.error.URLError, OSError) as error:
            raise UploadError(f"upload of {object_path} failed: {error}") from error


def uploader_from_env() -> SupabaseUploader:
    """Build the uploader from the Supabase environment variables.

    Returns:
        An uploader for the `recordings` bucket.

    Raises:
        RecordingError: If a variable is missing.
    """
    url = os.environ.get(SUPABASE_URL_ENV_VAR, "").strip()
    key = os.environ.get(SUPABASE_KEY_ENV_VAR, "").strip()
    missing = [
        name
        for name, value in ((SUPABASE_URL_ENV_VAR, url), (SUPABASE_KEY_ENV_VAR, key))
        if not value
    ]
    if missing:
        raise RecordingError(f"set {' and '.join(missing)} to upload, or pass --no-upload")
    return SupabaseUploader(url, key)


def check_participant_code(code: str) -> str:
    """Check that a participant code is anonymous, like `P01`.

    Args:
        code: Code given on the command line.

    Returns:
        The code unchanged.

    Raises:
        RecordingError: If the code does not have the form `P` followed by two digits.
    """
    if PARTICIPANT_CODE_PATTERN.fullmatch(code) is None:
        raise RecordingError(f"participant code {code!r} must look like P01, never a name")
    return code


def load_questions(ids: Sequence[str], questions_dir: Path = QUESTIONS_DIR) -> list[Question]:
    """Load the assigned questions from the pool of the backend.

    Args:
        ids: Ids of the questions assigned to the participant, in the order they are asked.
        questions_dir: Folder holding `en.yaml` and `it.yaml`.

    Returns:
        The questions, in the order of `ids`.

    Raises:
        RecordingError: If the pool cannot be read or an id is not in it.
    """
    try:
        en: list[dict[str, str]] = yaml.safe_load((questions_dir / "en.yaml").read_text("utf-8"))
        it: list[dict[str, str]] = yaml.safe_load((questions_dir / "it.yaml").read_text("utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise RecordingError(
            f"cannot read the question pool in {questions_dir}: {error}"
        ) from error
    pool = {question.id: question for question in pool_from_dicts(en, it)}
    unknown = [question_id for question_id in ids if question_id not in pool]
    if unknown:
        raise RecordingError(f"unknown question ids: {', '.join(unknown)}")
    return [pool[question_id] for question_id in ids]


def question_text(question: Question, language: Language) -> str:
    """Return the question in the participant's language.

    Args:
        question: A question of the pool.
        language: `en` or `it`.

    Returns:
        The text of the question.
    """
    return question.text_en if language == "en" else question.text_it


def random_digits(count: int) -> str:
    """Draw a fresh digit string with a secure random source.

    Args:
        count: Number of digits.

    Returns:
        The digits separated by spaces, e.g. `4 8 1 9 2 6`.
    """
    return " ".join(secrets.choice("0123456789") for _ in range(count))


def _numbered(prefix: str, count: int) -> list[str]:
    """Name `count` numbered FLAC files, e.g. `name_01.flac`.

    Args:
        prefix: Start of every file name.
        count: Number of files.

    Returns:
        The file names, numbered from 01.
    """
    return [f"{prefix}_{number:02d}.flac" for number in range(1, count + 1)]


def plan_session(
    session: str,
    questions: Sequence[Question],
    duress_question_id: str,
    language: Language,
    settings: Settings,
    *,
    include_stress: bool = True,
    draw_digits: Callable[[int], str] = random_digits,
) -> list[Take]:
    """List the takes of a session in the order of the protocol.

    Args:
        session: `s1` or `s2`.
        questions: The questions assigned to the participant.
        duress_question_id: The question whose duress answer is recorded.
        language: Language of the prompts, `en` or `it`.
        settings: Backend settings, for the clip length and the digit challenge.
        include_stress: Whether to add the optional stress takes of `s2`.
        draw_digits: Source of the digit strings, given the number of digits.

    Returns:
        The takes: name, calm answers, duress answer, stress answers, digit strings.

    Raises:
        RecordingError: If the session, the number of questions or the duress question is wrong.
    """
    if session not in SESSIONS:
        raise RecordingError(f"session must be one of {', '.join(SESSIONS)}, not {session!r}")
    if len(questions) != QUESTIONS_PER_PARTICIPANT:
        raise RecordingError(f"the protocol assigns {QUESTIONS_PER_PARTICIPANT} questions")
    if len({question.id for question in questions}) != len(questions):
        raise RecordingError("the assigned questions must be different")
    by_id = {question.id: question for question in questions}
    if duress_question_id not in by_id:
        raise RecordingError("the duress question must be one of the assigned questions")

    clip_s = settings.audio.max_clip_s
    takes = [
        Take(TakeKind.NAME, filename, "Say the name and surname.", clip_s)
        for filename in _numbered("name", NAME_TAKES[session])
    ]
    for question in questions:
        text = question_text(question, language)
        takes += [
            Take(TakeKind.CALM, filename, f"Answer calmly: {text}", clip_s)
            for filename in _numbered(f"{question.id}_calm", CALM_TAKES[session])
        ]
    duress = by_id[duress_question_id]
    takes += [
        Take(
            TakeKind.DURESS,
            filename,
            f"Give the duress answer: {question_text(duress, language)}",
            clip_s,
        )
        for filename in _numbered(f"{duress.id}_duress", DURESS_TAKES)
    ]
    if include_stress and session == STRESS_SESSION:
        for question in questions[:STRESS_QUESTIONS]:
            prompt = f"Answer quickly, the time is short: {question_text(question, language)}"
            takes += [
                Take(TakeKind.STRESS, filename, prompt, STRESS_TIME_LIMIT_S, countdown=True)
                for filename in _numbered(f"{question.id}_stress", 1)
            ]
    timeout_s = settings.challenge.timeout_s
    for filename in _numbered("digits", DIGIT_STRINGS):
        digits = draw_digits(settings.challenge.digits)
        prompt = f"Read the digits: {digits}"
        takes.append(
            Take(TakeKind.DIGITS, filename, prompt, timeout_s, countdown=True, digits=digits)
        )
    return takes


def object_path(participant: str, session: str, filename: str) -> str:
    """Return the path of a clip inside the bucket.

    Args:
        participant: Participant code, e.g. `P01`.
        session: `s1` or `s2`.
        filename: Name of the FLAC file.

    Returns:
        `<participant_code>/<session>/<filename>`.
    """
    return f"{participant}/{session}/{filename}"


def session_dir(data_dir: Path, participant: str, session: str) -> Path:
    """Return the local folder of a session.

    Args:
        data_dir: Data folder from the settings.
        participant: Participant code.
        session: `s1` or `s2`.

    Returns:
        `<data_dir>/recordings/<participant_code>/<session>`.
    """
    return data_dir / BUCKET / participant / session


def flac_bytes(samples: Samples, sample_rate_hz: int) -> bytes:
    """Encode mono 16-bit samples as FLAC.

    Args:
        samples: Mono 16-bit samples.
        sample_rate_hz: Sample rate, in Hz.

    Returns:
        The FLAC file content.
    """
    import soundfile as sf

    buffer = io.BytesIO()
    sf.write(buffer, samples, sample_rate_hz, format="FLAC", subtype="PCM_16")
    return buffer.getvalue()


def is_clipped(samples: Samples) -> bool:
    """Tell whether a clip reaches full scale, which means the level is too high.

    Args:
        samples: Mono 16-bit samples.

    Returns:
        True if any sample reaches the largest or smallest 16-bit value.
    """
    if samples.size == 0:
        return False
    limits = np.iinfo(np.int16)
    return bool(samples.max() >= limits.max or samples.min() <= limits.min)


class Session:
    """Runs the takes of a session with the operator at the keyboard."""

    def __init__(
        self,
        audio: AudioDevice,
        uploader: Uploader | None,
        sample_rate_hz: int,
        folder: Path,
        participant: str,
        session: str,
        ask: Callable[[str], str] = input,
        say: Callable[[str], None] = print,
    ) -> None:
        """Prepare the session.

        Args:
            audio: Microphone and speakers.
            uploader: Bucket client, or None to keep the clips only locally.
            sample_rate_hz: Sample rate of the clips, in Hz.
            folder: Local folder of the session.
            participant: Participant code.
            session: `s1` or `s2`.
            ask: Reads a line typed by the operator after showing a prompt.
            say: Shows a line to the operator.
        """
        self._audio = audio
        self._uploader = uploader
        self._sample_rate_hz = sample_rate_hz
        self._folder = folder
        self._participant = participant
        self._session = session
        self._ask = ask
        self._say = say

    def run(self, takes: Sequence[Take]) -> list[str]:
        """Record every take that is not saved yet, then save and upload it.

        Args:
            takes: The takes of the session, from `plan_session`.

        Returns:
            The files whose upload failed; they stay saved locally.
        """
        self._folder.mkdir(parents=True, exist_ok=True)
        failed: list[str] = []
        for number, take in enumerate(takes, start=1):
            path = self._folder / take.filename
            if path.exists():
                # An interrupted session is resumed without recording the kept takes again.
                self._say(f"[{number}/{len(takes)}] {take.filename} already saved, skipped.")
                continue
            self._say(f"\n[{number}/{len(takes)}] {take.filename}")
            data = flac_bytes(self._take(take), self._sample_rate_hz)
            if take.digits is not None:
                # Written before the clip: a saved clip is skipped on resume, so digits missing at
                # that point would be lost for good.
                path.with_suffix(".txt").write_text(take.digits, encoding="utf-8")
            path.write_bytes(data)
            if not self._upload(take.filename, data):
                failed.append(take.filename)
        return failed

    def upload_saved(self) -> list[str]:
        """Upload every FLAC file already saved in the session folder.

        Returns:
            The files whose upload failed.
        """
        failed: list[str] = []
        for path in sorted(self._folder.glob("*.flac")):
            if not self._upload(path.name, path.read_bytes()):
                failed.append(path.name)
        return failed

    def _upload(self, filename: str, data: bytes) -> bool:
        """Upload one clip, reporting a failure instead of stopping the session.

        Args:
            filename: Name of the FLAC file.
            data: Content of the file.

        Returns:
            True if the clip was uploaded or uploads are off.
        """
        if self._uploader is None:
            return True
        try:
            self._uploader.upload(object_path(self._participant, self._session, filename), data)
        except UploadError as error:
            self._say(f"Upload failed, the clip is kept locally: {error}")
            return False
        self._say(f"Uploaded {filename}.")
        return True

    def _take(self, take: Take) -> Samples:
        """Record a take until the operator keeps it.

        Args:
            take: The take to record.

        Returns:
            The kept samples.
        """
        while True:
            self._say(take.prompt)
            self._ask("Press Enter to start recording.")
            try:
                samples = self._record(take)
            except CaptureError as error:
                self._say(f"Recording failed, record this take again: {error}.")
                continue
            if samples.size == 0:
                self._say("Nothing was recorded, record it again.")
                continue
            if is_clipped(samples):
                self._say("Warning: the level is too high (clipping), a retake is advised.")
            choice = "p"
            while choice == "p":
                self._audio.play(samples, self._sample_rate_hz)
                choice = self._ask("[k]eep, [r]etake or [p]lay again? ").strip().lower()
                while choice not in ("k", "r", "p"):
                    choice = self._ask("Type k, r or p: ").strip().lower()
            if choice == "k":
                return samples

    def _record(self, take: Take) -> Samples:
        """Record one attempt, stopped by Enter or by the time limit of the take.

        Args:
            take: The take being recorded.

        Returns:
            The recorded samples.

        Raises:
            CaptureError: If the take could not be recorded.
        """
        stop, started = threading.Event(), threading.Event()
        holder: list[Samples] = []
        failures: list[CaptureError] = []

        def capture() -> None:
            try:
                holder.append(
                    self._audio.record(take.time_limit_s, stop, self._sample_rate_hz, started.set)
                )
            except CaptureError as error:
                failures.append(error)

        recorder = threading.Thread(target=capture, daemon=True)
        recorder.start()
        # The operator is told to speak only when the microphone is open, or the first word is cut.
        while not started.wait(START_STEP_S) and recorder.is_alive():
            pass
        if started.is_set():
            self._follow(take, recorder, stop, failures)
        recorder.join()
        if failures:
            raise failures[0]
        return holder[0] if holder else np.zeros(0, dtype=np.int16)

    def _follow(
        self,
        take: Take,
        recorder: threading.Thread,
        stop: threading.Event,
        failures: Sequence[CaptureError],
    ) -> None:
        """Show the progress of a recording and wait for the operator to stop it.

        Args:
            take: The take being recorded.
            recorder: Thread recording the take.
            stop: Event that ends the recording.
            failures: Filled by the thread if the recording fails.
        """
        reader = threading.Thread(target=self._wait_enter, args=(stop,), daemon=True)
        reader.start()
        self._say(f"Recording, press Enter to stop (at most {take.time_limit_s:g} s).")
        begin = time.monotonic()
        while recorder.is_alive():
            recorder.join(COUNTDOWN_STEP_S)
            left = take.time_limit_s - (time.monotonic() - begin)
            if take.countdown and recorder.is_alive() and not stop.is_set() and left > 0:
                self._say(f"{left:.0f} s left")
        if not stop.is_set():
            # The reader is still waiting for a line: it must get one before the next prompt.
            reason = "The recording stopped" if failures else "Time is up"
            self._say(f"{reason}. Press Enter to continue.")
        reader.join()

    def _wait_enter(self, stop: threading.Event) -> None:
        """Wait for the operator to press Enter, then stop the recording.

        Args:
            stop: Event that ends the recording.
        """
        self._ask("")
        stop.set()


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Read the command line, refusing to start without consent and a participant code.

    Args:
        argv: Arguments, without the program name; None reads `sys.argv`.

    Returns:
        The parsed arguments.
    """
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument("--participant", required=True, help="anonymous code, e.g. P01")
    parser.add_argument("--session", required=True, choices=SESSIONS)
    parser.add_argument(
        "--consent-confirmed",
        action="store_true",
        help="confirm that the signed consent form was checked",
    )
    parser.add_argument("--language", choices=LANGUAGES, help="default: asr.language")
    parser.add_argument(
        "--questions",
        help=f"the {QUESTIONS_PER_PARTICIPANT} assigned question ids, comma separated",
    )
    parser.add_argument("--duress-question", help="id of the question with the duress answer")
    parser.add_argument("--skip-stress", action="store_true", help="leave out the stress takes")
    uploads = parser.add_mutually_exclusive_group()
    uploads.add_argument("--no-upload", action="store_true", help="keep the clips only locally")
    uploads.add_argument(
        "--upload-only", action="store_true", help="upload the clips already saved and stop"
    )
    args = parser.parse_args(argv)
    if not args.consent_confirmed:
        parser.error("check the signed consent form first, then pass --consent-confirmed")
    try:
        check_participant_code(args.participant)
    except RecordingError as error:
        parser.error(str(error))
    if not args.upload_only and (args.questions is None or args.duress_question is None):
        parser.error("--questions and --duress-question are needed to record")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    """Run a recording session from the command line.

    Args:
        argv: Arguments, without the program name; None reads `sys.argv`.

    Returns:
        0 if every clip was saved and uploaded, 1 otherwise.
    """
    args = parse_args(argv)
    try:
        settings = load_settings()
        uploader = None if args.no_upload else uploader_from_env()
        session = Session(
            SoundDeviceAudio(),
            uploader,
            settings.audio.sample_rate_hz,
            session_dir(settings.paths.data_dir, args.participant, args.session),
            args.participant,
            args.session,
        )
        if args.upload_only:
            failed = session.upload_saved()
        else:
            ids = [part.strip() for part in args.questions.split(",") if part.strip()]
            takes = plan_session(
                args.session,
                load_questions(ids),
                args.duress_question,
                args.language or settings.asr.language,
                settings,
                include_stress=not args.skip_stress,
            )
            failed = session.run(takes)
    except RecordingError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if failed:
        print(f"Not uploaded: {', '.join(failed)}. Run again with --upload-only.", file=sys.stderr)
        return 1
    print("Session complete.")
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == [CAPTURE_ARGUMENT]:
        capture_worker(int(sys.argv[2]))
    sys.exit(main())
