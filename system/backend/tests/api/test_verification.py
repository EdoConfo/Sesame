"""Tests of the verification endpoints, on the app wired with the fake profile."""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any, Protocol

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sesame.adapters.asr.fake import FakeTranscriber
from sesame.adapters.storage.memory import MemoryAttemptStore
from sesame.api.deps import Container
from sesame.api.main import create_app
from sesame.config import ScoreNormParams, Settings, load_settings
from tests.audio_fixtures import silence, to_wav_bytes, tone

# Two questions keep the tests fast: the fake encoder runs a pure Python filter bank.
ASSIGNED = 2
NAME = "Ada Lovelace"
UNKNOWN_NAME = "Grace Hopper"
REGULAR_TEXT = "rex"
WRONG_TEXT = "fido"
VOICE_HZ = 220.0
OTHER_VOICE_HZ = 330.0
# Close enough to the enrolled voice for right answers and digits to lift the fused score to
# `t_final`, while the voice score alone stays below the default `t_voice`.
CLOSE_VOICE_HZ = 265.0
CLIP_S = 1.0
# The fake encoder ignores the amplitude, so these clips are one voice, while the different
# amplitudes give each clip its own transcript in the fake recognizer.
TAKE_AMPLITUDES = (0.5, 0.48, 0.46, 0.44, 0.42)
ANSWER_AMPLITUDE = 0.3
DIGITS_AMPLITUDE = 0.35
UNKNOWN_ID = "00000000-0000-4000-8000-000000000000"
WAV_TYPE = "audio/wav"
SESSION_PATHS = {
    "/sessions": ("post", "201"),
    "/sessions/{session_id}/name": ("post", "200"),
    "/sessions/{session_id}/question": ("get", "200"),
    "/sessions/{session_id}/answer": ("post", "200"),
    "/sessions/{session_id}/challenge": ("get", "200"),
    "/sessions/{session_id}/digits": ("post", "200"),
    "/sessions/{session_id}/label": ("post", "200"),
}


class Response(Protocol):
    """The part of a test client response these tests read.

    The test client may come from either HTTP library, so neither response class is named.
    """

    @property
    def status_code(self) -> int:
        """HTTP status of the response."""
        ...

    def json(self) -> Any:  # noqa: ANN401
        """Return the decoded JSON body."""
        ...


@pytest.fixture
def settings() -> Settings:
    """Return the default settings with fewer questions and the fake encoder's score range."""
    loaded = load_settings()
    # The fake encoder scores in [0, 1], so its scores are normalized on that range rather than
    # on the placeholder range of the cosine similarity of the real models.
    voice_range = ScoreNormParams(min=0.0, max=1.0, mean=0.5, std=0.25)
    verification = loaded.verification
    return replace(
        loaded,
        questions=replace(loaded.questions, assigned_per_user=ASSIGNED),
        verification=replace(
            verification, norm_params=replace(verification.norm_params, voice=voice_range)
        ),
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    """Return a client of a started app wired with the fake profile."""
    with TestClient(create_app(lambda: settings)) as started:
        yield started


def _container(client: TestClient) -> Container:
    """Return the container the app built at startup."""
    app = client.app
    assert isinstance(app, FastAPI)
    container = app.state.container
    assert isinstance(container, Container)
    return container


def _clip(frequency_hz: float = VOICE_HZ, amplitude: float = ANSWER_AMPLITUDE) -> bytes:
    """Return a WAV clip with one second of tone, which the fake detector calls speech."""
    return to_wav_bytes(tone(frequency_hz, CLIP_S, amplitude=amplitude))


def _script(client: TestClient, wav: bytes, text: str) -> None:
    """Make the fake transcriber return `text` for the clip the service will transcribe."""
    container = _container(client)
    transcriber = container.adapters.transcriber
    assert isinstance(transcriber, FakeTranscriber)
    settings = container.admin.settings
    decoded = container.adapters.decoder.decode(wav, settings.audio.sample_rate_hz)
    transcriber.register(container.adapters.vad.trim(decoded), text)


def _upload(wav: bytes) -> dict[str, tuple[str, bytes, str]]:
    """Return the multipart files of a request uploading one clip."""
    return {"audio": ("clip.wav", wav, WAV_TYPE)}


def _error_code(response: Response) -> str:
    """Return the error code of an error response."""
    body: dict[str, str] = response.json()
    return body["code"]


def _enroll(client: TestClient, settings: Settings) -> None:
    """Enroll `NAME` through the enrollment endpoints, answering every question `rex`."""
    started = client.post("/enrollments", json={"name": NAME, "language": "en"}).json()
    enrollment_id = started["enrollment_id"]
    for amplitude in TAKE_AMPLITUDES[: settings.speaker.enrollment_takes.min]:
        response = client.post(
            f"/enrollments/{enrollment_id}/voice",
            files=_upload(_clip(amplitude=amplitude)),
        )
        assert response.status_code == 200
    answer = _clip()
    _script(client, answer, REGULAR_TEXT)
    for question_id in started["question_ids"]:
        response = client.post(
            f"/enrollments/{enrollment_id}/answers/{question_id}", files=_upload(answer)
        )
        assert response.status_code == 200
    assert client.post(f"/enrollments/{enrollment_id}/finish").status_code == 201


def _start(client: TestClient) -> str:
    """Open a verification session in English and return its identifier."""
    response = client.post("/sessions", json={"language": "en"})
    assert response.status_code == 201
    session_id: str = response.json()["session_id"]
    return session_id


def _say_name(client: TestClient, session_id: str, name: str, frequency_hz: float) -> Response:
    """Script the transcript of a name clip, then upload it."""
    wav = _clip(frequency_hz, amplitude=TAKE_AMPLITUDES[0])
    _script(client, wav, name)
    return client.post(f"/sessions/{session_id}/name", files=_upload(wav))


def _answer_all(
    client: TestClient, session_id: str, text: str, frequency_hz: float
) -> list[Response]:
    """Answer every question of the session with the same clip; return the answer responses."""
    wav = _clip(frequency_hz)
    _script(client, wav, text)
    responses: list[Response] = []
    while not client.get(f"/sessions/{session_id}/question").json()["done"]:
        responses.append(client.post(f"/sessions/{session_id}/answer", files=_upload(wav)))
    return responses


def _say_digits(client: TestClient, session_id: str, frequency_hz: float) -> Response:
    """Ask for the challenge, script a clip saying its digits and upload it."""
    digits = client.get(f"/sessions/{session_id}/challenge").json()["digits"]
    wav = _clip(frequency_hz, amplitude=DIGITS_AMPLITUDE)
    _script(client, wav, " ".join(digits))
    return client.post(f"/sessions/{session_id}/digits", files=_upload(wav))


def test_genuine_user_is_accepted(client: TestClient, settings: Settings) -> None:
    """The enrolled voice with the right answers and digits gets in at the last step."""
    _enroll(client, settings)
    session_id = _start(client)

    named = _say_name(client, session_id, NAME, VOICE_HZ)
    answers = _answer_all(client, session_id, REGULAR_TEXT, VOICE_HZ)
    decided = _say_digits(client, session_id, VOICE_HZ)

    assert named.json() == {"session_id": session_id, "step": "name"}
    assert answers
    assert all(
        response.json() == {"session_id": session_id, "step": "answer"} for response in answers
    )
    assert decided.status_code == 200
    assert decided.json() == {"outcome": "accept"}


def test_unknown_name_is_rejected_only_at_the_end(client: TestClient) -> None:
    """A name that is not enrolled goes through every step and is rejected by the last one."""
    session_id = _start(client)

    named = _say_name(client, session_id, UNKNOWN_NAME, OTHER_VOICE_HZ)
    answers = _answer_all(client, session_id, WRONG_TEXT, OTHER_VOICE_HZ)
    decided = _say_digits(client, session_id, OTHER_VOICE_HZ)

    assert named.status_code == 200
    assert answers
    assert all(response.status_code == 200 for response in answers)
    assert decided.json() == {"outcome": "reject"}


def test_steps_before_the_last_reveal_nothing(client: TestClient, settings: Settings) -> None:
    """An impostor and the genuine user get the same responses until the decision."""
    _enroll(client, settings)
    genuine = _start(client)
    impostor = _start(client)

    genuine_name = _say_name(client, genuine, NAME, VOICE_HZ).json()
    impostor_name = _say_name(client, impostor, UNKNOWN_NAME, OTHER_VOICE_HZ).json()
    genuine_answers = _answer_all(client, genuine, REGULAR_TEXT, VOICE_HZ)
    impostor_answers = _answer_all(client, impostor, WRONG_TEXT, OTHER_VOICE_HZ)

    assert genuine_name | {"session_id": ""} == impostor_name | {"session_id": ""}
    for response in (*genuine_answers, *impostor_answers):
        assert set(response.json()) == {"session_id", "step"}
        assert response.json()["step"] == "answer"


def test_every_answer_wrong_looks_like_an_acceptance(
    client: TestClient, settings: Settings
) -> None:
    """Every step answers the same for right and wrong answers; only the outcome value differs."""
    _enroll(client, settings)
    runs: list[list[tuple[int, dict[str, str]]]] = []
    for text in (REGULAR_TEXT, WRONG_TEXT):
        session_id = _start(client)
        responses = [
            _say_name(client, session_id, NAME, VOICE_HZ),
            *_answer_all(client, session_id, text, VOICE_HZ),
            _say_digits(client, session_id, VOICE_HZ),
        ]
        runs.append(
            [
                (response.status_code, {**response.json(), "session_id": ""})
                for response in responses
            ]
        )

    accepted, alarm = runs
    assert accepted[:-1] == alarm[:-1]
    assert accepted[-1] == (200, {"outcome": "accept", "session_id": ""})
    assert alarm[-1] == (200, {"outcome": "alarm", "session_id": ""})


def test_demo_details_show_the_coercion_signal(settings: Settings) -> None:
    """With demo mode on, every answer wrong with a matching voice is reported as `duress`."""
    demo_settings = replace(settings, demo_mode=True)
    with TestClient(create_app(lambda: demo_settings)) as client:
        _enroll(client, demo_settings)
        session_id = _start(client)
        _say_name(client, session_id, NAME, VOICE_HZ)
        _answer_all(client, session_id, WRONG_TEXT, VOICE_HZ)
        decided = _say_digits(client, session_id, VOICE_HZ).json()

    assert decided["outcome"] == "alarm"
    assert decided["demo"]["duress"] is True
    assert decided["demo"]["answers_ok"] == 0
    assert decided["demo"]["answers_asked"] == demo_settings.questions.min_asked


def test_demo_details_are_absent_when_demo_mode_is_off(
    client: TestClient, settings: Settings
) -> None:
    """With demo mode off, no decision carries the scores behind it, accepted or rejected."""
    _enroll(client, settings)
    genuine = _start(client)
    unknown = _start(client)
    _say_name(client, genuine, NAME, VOICE_HZ)
    _say_name(client, unknown, UNKNOWN_NAME, OTHER_VOICE_HZ)
    _answer_all(client, genuine, REGULAR_TEXT, VOICE_HZ)
    _answer_all(client, unknown, WRONG_TEXT, OTHER_VOICE_HZ)

    accepted = _say_digits(client, genuine, VOICE_HZ).json()
    rejected = _say_digits(client, unknown, OTHER_VOICE_HZ).json()

    assert settings.demo_mode is False
    assert accepted == {"outcome": "accept"}
    assert rejected == {"outcome": "reject"}


def test_demo_details_are_returned_when_demo_mode_is_on(settings: Settings) -> None:
    """With demo mode on, the decision comes with the scores, thresholds and checks behind it."""
    demo_settings = replace(settings, demo_mode=True)
    with TestClient(create_app(lambda: demo_settings)) as client:
        _enroll(client, demo_settings)
        session_id = _start(client)
        named = _say_name(client, session_id, NAME, VOICE_HZ)
        answers = _answer_all(client, session_id, REGULAR_TEXT, VOICE_HZ)
        decided = _say_digits(client, session_id, VOICE_HZ).json()

    demo = decided["demo"]
    assert decided["outcome"] == "accept"
    # Every real question is paired with a decoy, so fewer real questions count than were asked.
    assert 0 < demo["answers_ok"] == demo["answers_asked"] < len(answers)
    assert demo["digits_ok"] is True
    assert demo["duress"] is False
    assert demo["fused"] >= demo["t_final"] == demo_settings.verification.t_final
    assert demo["voice"] >= demo["t_voice"] == demo_settings.verification.t_voice
    # The setting is a bona fide probability, while the details compare spoof probabilities.
    assert demo["spoof_threshold"] == pytest.approx(1.0 - demo_settings.antispoof.threshold)
    assert demo["stress_threshold"] == demo_settings.prosody.stress_threshold
    assert set(named.json()) == {"session_id", "step", "analysis"}


def test_demo_details_show_a_rejection_by_the_voice_check(settings: Settings) -> None:
    """Right answers and digits in a close voice are rejected, and `t_voice` shows why."""
    demo_settings = replace(settings, demo_mode=True)
    with TestClient(create_app(lambda: demo_settings)) as client:
        _enroll(client, demo_settings)
        session_id = _start(client)
        _say_name(client, session_id, NAME, CLOSE_VOICE_HZ)
        _answer_all(client, session_id, REGULAR_TEXT, CLOSE_VOICE_HZ)
        decided = _say_digits(client, session_id, CLOSE_VOICE_HZ).json()

    demo = decided["demo"]
    assert decided["outcome"] == "reject"
    assert demo["fused"] >= demo["t_final"]
    assert demo["voice"] < demo["t_voice"] == demo_settings.verification.t_voice


def test_demo_details_follow_demo_mode_changed_at_runtime(
    client: TestClient, settings: Settings
) -> None:
    """Turning demo mode on from the admin panel adds the details to the next decision."""
    _enroll(client, settings)
    session_id = _start(client)
    _say_name(client, session_id, NAME, VOICE_HZ)
    _answer_all(client, session_id, REGULAR_TEXT, VOICE_HZ)

    switched = client.put("/admin/demo-mode", json={"enabled": True})
    decided = _say_digits(client, session_id, VOICE_HZ).json()

    assert switched.status_code == 200
    assert decided["outcome"] == "accept"
    assert "demo" in decided


def _label_of(client: TestClient, session_id: str) -> str | None:
    """Return the label stored on the attempt of a decided session, or None if it has none."""
    container = _container(client)
    attempt_id = container.verification.session(session_id).attempt_id
    assert attempt_id is not None
    attempts = container.adapters.attempts
    assert isinstance(attempts, MemoryAttemptStore)
    label = attempts.label_of(attempt_id)
    return None if label is None else label.value


def _decided(client: TestClient, settings: Settings) -> str:
    """Enroll `NAME`, verify the genuine user up to the decision and return the session."""
    _enroll(client, settings)
    session_id = _start(client)
    _say_name(client, session_id, NAME, VOICE_HZ)
    _answer_all(client, session_id, REGULAR_TEXT, VOICE_HZ)
    assert _say_digits(client, session_id, VOICE_HZ).status_code == 200
    return session_id


@pytest.mark.parametrize("true_label", ["genuine", "impostor", "replay", "clone"])
def test_demo_mode_labels_the_attempt_after_the_decision(
    settings: Settings, true_label: str
) -> None:
    """In demo mode the operator labels a decided session and the label reaches its attempt."""
    demo_settings = replace(settings, demo_mode=True)
    with TestClient(create_app(lambda: demo_settings)) as client:
        session_id = _decided(client, demo_settings)
        response = client.post(f"/sessions/{session_id}/label", json={"true_label": true_label})
        stored = _label_of(client, session_id)

    assert response.status_code == 200
    assert response.json() == {"session_id": session_id, "true_label": true_label}
    assert stored == true_label


def test_label_is_not_found_when_demo_mode_is_off(client: TestClient, settings: Settings) -> None:
    """With demo mode off the label step answers as for a session that does not exist."""
    session_id = _decided(client, settings)

    response = client.post(f"/sessions/{session_id}/label", json={"true_label": "genuine"})

    assert response.status_code == 404
    assert _error_code(response) == "session_not_found"
    assert _label_of(client, session_id) is None


def test_label_before_the_decision_is_refused(settings: Settings) -> None:
    """A session is labelled only once the digits step has returned its decision."""
    demo_settings = replace(settings, demo_mode=True)
    with TestClient(create_app(lambda: demo_settings)) as client:
        session_id = _start(client)
        _say_name(client, session_id, UNKNOWN_NAME, OTHER_VOICE_HZ)
        response = client.post(f"/sessions/{session_id}/label", json={"true_label": "impostor"})

    assert response.status_code == 409
    assert _error_code(response) == "step_out_of_order"


def test_label_must_be_a_kind_of_speaker(settings: Settings) -> None:
    """A name or any other value outside the four labels is refused before the service."""
    demo_settings = replace(settings, demo_mode=True)
    with TestClient(create_app(lambda: demo_settings)) as client:
        session_id = _decided(client, demo_settings)
        response = client.post(f"/sessions/{session_id}/label", json={"true_label": NAME})
        stored = _label_of(client, session_id)

    assert response.status_code == 422
    assert stored is None


def test_start_returns_the_session_time_limit(client: TestClient, settings: Settings) -> None:
    """The start response gives the session identifier and its time limit."""
    response = client.post("/sessions", json={"language": "it"})

    assert response.status_code == 201
    assert response.json()["expires_in_s"] == settings.verification.session_ttl_s


def test_start_returns_the_longest_clip_accepted(client: TestClient, settings: Settings) -> None:
    """The start response gives the clip length limit, so the recorder can stop in time."""
    response = client.post("/sessions", json={"language": "en"})

    assert response.status_code == 201
    assert response.json()["max_clip_s"] == settings.audio.max_clip_s


def test_unsupported_language_is_refused(client: TestClient) -> None:
    """A language other than English or Italian is refused at the start."""
    response = client.post("/sessions", json={"language": "fr"})

    assert response.status_code == 422
    assert _error_code(response) == "invalid_language"


def test_question_is_repeated_until_answered(client: TestClient, settings: Settings) -> None:
    """Asking twice gives the same question and the configured answer time."""
    session_id = _start(client)
    _say_name(client, session_id, UNKNOWN_NAME, OTHER_VOICE_HZ)

    first = client.get(f"/sessions/{session_id}/question").json()
    second = client.get(f"/sessions/{session_id}/question").json()

    assert first == second
    assert first["question"]
    assert first["done"] is False
    assert first["answer_timeout_s"] == settings.questions.answer_timeout_s


def test_challenge_is_drawn_once(client: TestClient, settings: Settings) -> None:
    """Asking twice gives the same digits and the configured time to repeat them."""
    session_id = _start(client)
    _say_name(client, session_id, UNKNOWN_NAME, OTHER_VOICE_HZ)
    _answer_all(client, session_id, WRONG_TEXT, OTHER_VOICE_HZ)

    first = client.get(f"/sessions/{session_id}/challenge").json()
    second = client.get(f"/sessions/{session_id}/challenge").json()

    assert first == second
    assert len(first["digits"]) == settings.challenge.digits
    assert first["digits"].isdigit()
    assert first["timeout_s"] == settings.challenge.timeout_s


def test_unknown_session_is_not_found(client: TestClient) -> None:
    """Every step on an unknown session answers 404."""
    responses = [
        client.post(f"/sessions/{UNKNOWN_ID}/name", files=_upload(_clip())),
        client.get(f"/sessions/{UNKNOWN_ID}/question"),
        client.post(f"/sessions/{UNKNOWN_ID}/answer", files=_upload(_clip())),
        client.get(f"/sessions/{UNKNOWN_ID}/challenge"),
        client.post(f"/sessions/{UNKNOWN_ID}/digits", files=_upload(_clip())),
        client.post(f"/sessions/{UNKNOWN_ID}/label", json={"true_label": "genuine"}),
    ]

    for response in responses:
        assert response.status_code == 404
        assert _error_code(response) == "session_not_found"


def test_steps_out_of_order_are_refused(client: TestClient) -> None:
    """Questions, answers, challenge and digits before the name step are refused."""
    session_id = _start(client)
    responses = [
        client.get(f"/sessions/{session_id}/question"),
        client.post(f"/sessions/{session_id}/answer", files=_upload(_clip())),
        client.get(f"/sessions/{session_id}/challenge"),
        client.post(f"/sessions/{session_id}/digits", files=_upload(_clip())),
    ]

    for response in responses:
        assert response.status_code == 409
        assert _error_code(response) == "step_out_of_order"


def test_name_can_be_sent_once(client: TestClient) -> None:
    """A second name in the same session is refused."""
    session_id = _start(client)
    _say_name(client, session_id, UNKNOWN_NAME, OTHER_VOICE_HZ)

    response = _say_name(client, session_id, NAME, VOICE_HZ)

    assert response.status_code == 409
    assert _error_code(response) == "step_out_of_order"


def test_unrecognized_name_can_be_said_again(client: TestClient) -> None:
    """A clip in which no name is recognized is refused and the name step stays open."""
    session_id = _start(client)

    mumbled = client.post(f"/sessions/{session_id}/name", files=_upload(_clip(amplitude=0.21)))
    retried = _say_name(client, session_id, UNKNOWN_NAME, OTHER_VOICE_HZ)

    assert mumbled.status_code == 422
    assert _error_code(mumbled) == "name_not_recognized"
    assert retried.status_code == 200


def test_silent_clip_is_refused(client: TestClient) -> None:
    """A clip without speech is refused with its own code."""
    session_id = _start(client)

    response = client.post(
        f"/sessions/{session_id}/name", files=_upload(to_wav_bytes(silence(CLIP_S)))
    )

    assert response.status_code == 422
    assert _error_code(response) == "clip_silent"


def test_unreadable_clip_is_refused(client: TestClient) -> None:
    """A file that is not audio is refused as an invalid clip."""
    session_id = _start(client)

    response = client.post(
        f"/sessions/{session_id}/name", files={"audio": ("clip.wav", b"no", WAV_TYPE)}
    )

    assert response.status_code == 422
    assert _error_code(response) == "clip_invalid"


def test_endpoints_are_documented(client: TestClient) -> None:
    """Every verification endpoint has its tag, summary, description and error responses."""
    schema = client.get("/openapi.json").json()

    for path, (method, success) in SESSION_PATHS.items():
        operation = schema["paths"][path][method]
        assert operation["tags"] == ["verification"]
        assert operation["summary"]
        assert operation["description"]
        assert success in operation["responses"]
        assert any(status.startswith("4") for status in operation["responses"])


def test_schemas_have_examples_and_field_descriptions(client: TestClient) -> None:
    """Every verification body has an example and a description for each field."""
    components = client.get("/openapi.json").json()["components"]["schemas"]
    names = (
        "StartSessionRequest",
        "StartSessionResponse",
        "ClipReceivedResponse",
        "QuestionResponse",
        "ChallengeResponse",
        "VerificationResultResponse",
        "DemoDetails",
        "LabelRequest",
        "LabelResponse",
    )

    for name in names:
        schema = components[name]
        assert "example" in schema
        assert all("description" in field for field in schema["properties"].values())


def test_clips_are_uploaded_as_multipart(client: TestClient) -> None:
    """The clip endpoints take the audio as a multipart file, never inside JSON."""
    schema = client.get("/openapi.json").json()

    for path in (
        "/sessions/{session_id}/name",
        "/sessions/{session_id}/answer",
        "/sessions/{session_id}/digits",
    ):
        content = schema["paths"][path]["post"]["requestBody"]["content"]
        assert list(content) == ["multipart/form-data"]


def test_every_reply_carries_the_analysis_when_demo_mode_is_on(
    client: TestClient, settings: Settings
) -> None:
    """Demo mode turned on by the admin adds text, scores and checks to every clip."""
    _enroll(client, settings)
    client.put("/admin/demo-mode", json={"enabled": True})
    session_id = _start(client)

    named = _say_name(client, session_id, NAME, VOICE_HZ).json()
    answers = [
        response.json() for response in _answer_all(client, session_id, REGULAR_TEXT, VOICE_HZ)
    ]
    decided = _say_digits(client, session_id, VOICE_HZ).json()

    assert named == {"session_id": session_id, "step": "name", "analysis": named["analysis"]}
    assert named["analysis"] == {
        "heard": NAME,
        "voice": pytest.approx(1.0),
        "t_low": settings.verification.t_low,
        "t_high": settings.verification.t_high,
        "t_voice": settings.verification.t_voice,
        "spoof": pytest.approx(0.0),
        "spoof_threshold": pytest.approx(1.0 - settings.antispoof.threshold),
        "stress": named["analysis"]["stress"],
        "stress_threshold": settings.prosody.stress_threshold,
        "answer_ok": None,
        "digits_ok": None,
    }
    assert named["analysis"]["stress"] is not None
    assert {answer["analysis"]["answer_ok"] for answer in answers} == {True, False}
    for answer in answers:
        # The nulls are sent, so that a client can tell them from a missing analysis.
        assert set(answer["analysis"]) == set(named["analysis"])
        assert answer["analysis"]["heard"] == REGULAR_TEXT
        assert (answer["analysis"]["voice"] is None) is not answer["analysis"]["answer_ok"]
    assert set(decided) == {"outcome", "demo", "analysis"}
    assert decided["analysis"]["digits_ok"] is True
    assert set(decided["analysis"]) == set(named["analysis"])


def test_analysis_stops_when_demo_mode_is_turned_off_during_a_session(
    client: TestClient, settings: Settings
) -> None:
    """The replies after the change are the plain ones, down to the decision."""
    _enroll(client, settings)
    client.put("/admin/demo-mode", json={"enabled": True})
    session_id = _start(client)
    named = _say_name(client, session_id, NAME, VOICE_HZ).json()

    client.put("/admin/demo-mode", json={"enabled": False})
    answers = _answer_all(client, session_id, REGULAR_TEXT, VOICE_HZ)
    decided = _say_digits(client, session_id, VOICE_HZ).json()

    assert "analysis" in named
    assert answers
    for answer in answers:
        assert answer.json() == {"session_id": session_id, "step": "answer"}
    assert decided == {"outcome": "accept"}
