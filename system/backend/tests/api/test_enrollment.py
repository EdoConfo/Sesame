"""Tests of the enrollment endpoints, on the app wired with the fake profile."""

from collections.abc import Iterator
from dataclasses import replace
from typing import Any, Protocol

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sesame.adapters.asr.fake import FakeTranscriber
from sesame.api.deps import Container
from sesame.api.main import create_app
from sesame.config import Settings, load_question_pool, load_settings
from tests.audio_fixtures import silence, to_wav_bytes, tone

# Two questions keep the tests fast: the fake encoder runs a pure Python filter bank.
ASSIGNED = 2
NAME = "Ada Lovelace"
CLIP_S = 1.0
# Distinct frequencies give each clip its own transcript and its own voice embedding.
NAME_TAKE_HZ = (220.0, 230.0, 240.0, 250.0, 260.0, 270.0)
ANSWER_HZ = (600.0, 650.0)
SECOND_ANSWER_HZ = 1500.0
UNKNOWN_ID = "00000000-0000-4000-8000-000000000000"
WAV_TYPE = "audio/wav"
ANALYSIS_FIELDS: tuple[str, ...] = (
    "heard",
    "voice",
    "t_low",
    "t_high",
    "t_voice",
    "spoof",
    "spoof_threshold",
    "stress",
    "stress_threshold",
    "answer_ok",
    "digits_ok",
)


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
    """Return the default settings with fewer assigned questions."""
    loaded = load_settings()
    return replace(loaded, questions=replace(loaded.questions, assigned_per_user=ASSIGNED))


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


def _clip(frequency_hz: float) -> bytes:
    """Return a WAV clip with one second of tone, which the fake detector calls speech."""
    return to_wav_bytes(tone(frequency_hz, CLIP_S))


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


def _start(client: TestClient, name: str = NAME) -> dict[str, object]:
    """Start an enrollment and return the body of the response."""
    response = client.post("/enrollments", json={"name": name, "language": "en"})
    assert response.status_code == 201
    body: dict[str, object] = response.json()
    return body


def _question_ids(started: dict[str, object]) -> list[str]:
    """Return the question ids of a start response."""
    question_ids = started["question_ids"]
    assert isinstance(question_ids, list)
    return [str(question_id) for question_id in question_ids]


def _add_take(client: TestClient, enrollment_id: object, frequency_hz: float) -> Response:
    """Upload one name take."""
    return client.post(f"/enrollments/{enrollment_id}/voice", files=_upload(_clip(frequency_hz)))


def _add_answer(
    client: TestClient,
    enrollment_id: object,
    question_id: str,
    frequency_hz: float,
    text: str,
) -> Response:
    """Script the transcript of an answer clip, then upload it."""
    wav = _clip(frequency_hz)
    _script(client, wav, text)
    return client.post(
        f"/enrollments/{enrollment_id}/answers/{question_id}",
        files=_upload(wav),
    )


def _replace_take(
    client: TestClient, enrollment_id: object, take: int, frequency_hz: float
) -> Response:
    """Upload a new recording of a name take."""
    return client.put(
        f"/enrollments/{enrollment_id}/voice/{take}", files=_upload(_clip(frequency_hz))
    )


def _replace_answer(
    client: TestClient,
    enrollment_id: object,
    question_id: str,
    frequency_hz: float,
    text: str,
) -> Response:
    """Script the transcript of a new answer clip, then upload it in place of the old one."""
    wav = _clip(frequency_hz)
    _script(client, wav, text)
    return client.put(f"/enrollments/{enrollment_id}/answers/{question_id}", files=_upload(wav))


def _ready_to_finish(client: TestClient, settings: Settings) -> str:
    """Start an enrollment and give it the minimum takes and every answer; return its id."""
    started = _start(client)
    enrollment_id = str(started["enrollment_id"])
    for frequency_hz in NAME_TAKE_HZ[: settings.speaker.enrollment_takes.min]:
        assert _add_take(client, enrollment_id, frequency_hz).status_code == 200
    for index, question_id in enumerate(_question_ids(started)):
        response = _add_answer(
            client, enrollment_id, question_id, ANSWER_HZ[index], f"blue {index}"
        )
        assert response.status_code == 200
    return enrollment_id


def _error_code(response: Response) -> str:
    """Return the error code of an error response."""
    body: dict[str, str] = response.json()
    return body["code"]


def test_full_enrollment_stores_a_profile(client: TestClient, settings: Settings) -> None:
    """Start, takes, answers and finish store one profile under the claimed name."""
    enrollment_id = _ready_to_finish(client, settings)

    response = client.post(f"/enrollments/{enrollment_id}/finish")

    assert response.status_code == 201
    profile_id = response.json()["profile_id"]
    stored = _container(client).adapters.profiles.list_profiles()
    assert [profile.id for profile in stored] == [profile_id]


def test_start_returns_the_questions_and_the_take_limits(
    client: TestClient, settings: Settings
) -> None:
    """The start response says what to answer, how many name takes to record and how long."""
    started = _start(client)

    takes = settings.speaker.enrollment_takes
    assert len(_question_ids(started)) == ASSIGNED
    assert started["min_name_takes"] == takes.min
    assert started["max_name_takes"] == takes.max
    assert started["max_clip_s"] == settings.audio.max_clip_s
    assert NAME not in str(started)


@pytest.mark.parametrize("language", ["en", "it"])
def test_start_returns_the_question_texts_in_the_language(
    client: TestClient, settings: Settings, language: str
) -> None:
    """Each assigned question comes with its text from the pool, in the enrollment language."""
    response = client.post("/enrollments", json={"name": NAME, "language": language})
    assert response.status_code == 201
    started: dict[str, object] = response.json()

    pool = {
        question.id: question.text_en if language == "en" else question.text_it
        for question in load_question_pool(settings.questions.pool_size)
    }
    expected = [
        {"id": question_id, "text": pool[question_id]} for question_id in _question_ids(started)
    ]
    assert started["questions"] == expected


def test_name_takes_are_counted(client: TestClient) -> None:
    """Each accepted name take returns how many takes the enrollment has."""
    enrollment_id = _start(client)["enrollment_id"]

    first = _add_take(client, enrollment_id, NAME_TAKE_HZ[0])
    second = _add_take(client, enrollment_id, NAME_TAKE_HZ[1])

    assert first.json() == {"name_takes": 1}
    assert second.json() == {"name_takes": 2}


def test_answer_returns_its_question_only(client: TestClient) -> None:
    """An accepted answer echoes its question and never its transcript."""
    started = _start(client)
    question_id = _question_ids(started)[0]

    response = _add_answer(
        client, started["enrollment_id"], question_id, ANSWER_HZ[0], "secret pizza"
    )

    assert response.status_code == 200
    assert response.json() == {"question_id": question_id}


def test_second_answer_to_a_question_is_refused(client: TestClient) -> None:
    """Each question takes one answer, even when the second one differs."""
    started = _start(client)
    question_id = _question_ids(started)[0]
    enrollment_id = started["enrollment_id"]

    accepted = _add_answer(client, enrollment_id, question_id, ANSWER_HZ[0], "red")
    refused = _add_answer(client, enrollment_id, question_id, SECOND_ANSWER_HZ, "green")

    assert accepted.status_code == 200
    assert refused.status_code == 409
    assert _error_code(refused) == "answer_exists"


def test_take_can_be_replaced(client: TestClient) -> None:
    """A take already sent is recorded again without changing the number of takes."""
    enrollment_id = _start(client)["enrollment_id"]
    _add_take(client, enrollment_id, NAME_TAKE_HZ[0])
    _add_take(client, enrollment_id, NAME_TAKE_HZ[1])

    response = _replace_take(client, enrollment_id, 1, NAME_TAKE_HZ[2])

    assert response.status_code == 200
    assert response.json() == {"name_takes": 2}


def test_answer_can_be_replaced(client: TestClient, settings: Settings) -> None:
    """The profile holds the new answer, and the response never its transcript."""
    started = _start(client)
    enrollment_id = started["enrollment_id"]
    for frequency_hz in NAME_TAKE_HZ[: settings.speaker.enrollment_takes.min]:
        _add_take(client, enrollment_id, frequency_hz)
    first, second = _question_ids(started)
    _add_answer(client, enrollment_id, first, ANSWER_HZ[0], "red")
    _add_answer(client, enrollment_id, second, ANSWER_HZ[1], "blue")

    response = _replace_answer(client, enrollment_id, first, SECOND_ANSWER_HZ, "green")

    assert response.status_code == 200
    assert response.json() == {"question_id": first}
    assert client.post(f"/enrollments/{enrollment_id}/finish").status_code == 201
    adapters = _container(client).adapters
    (profile,) = adapters.profiles.list_profiles()
    stored = profile.answers[0]
    assert adapters.answer_hasher.verify("green", stored.salt, stored.answer_hash)
    assert not adapters.answer_hasher.verify("red", stored.salt, stored.answer_hash)


@pytest.mark.parametrize("take", [0, 2])
def test_take_never_sent_cannot_be_replaced(client: TestClient, take: int) -> None:
    """Replacing a take that does not exist has its own error code."""
    enrollment_id = _start(client)["enrollment_id"]
    _add_take(client, enrollment_id, NAME_TAKE_HZ[0])

    response = _replace_take(client, enrollment_id, take, NAME_TAKE_HZ[1])

    assert response.status_code == 404
    assert _error_code(response) == "take_not_found"


def test_answer_never_sent_cannot_be_replaced(client: TestClient) -> None:
    """Replacing an answer that was never given has its own error code."""
    started = _start(client)
    question_id = _question_ids(started)[0]

    response = _replace_answer(client, started["enrollment_id"], question_id, ANSWER_HZ[0], "blue")

    assert response.status_code == 404
    assert _error_code(response) == "answer_not_found"


def test_silent_replacements_are_refused(client: TestClient) -> None:
    """A new clip goes through the same checks as the first one."""
    started = _start(client)
    enrollment_id = started["enrollment_id"]
    question_id = _question_ids(started)[0]
    _add_take(client, enrollment_id, NAME_TAKE_HZ[0])
    _add_answer(client, enrollment_id, question_id, ANSWER_HZ[0], "blue")
    silent = to_wav_bytes(silence(CLIP_S))

    for path in ("voice/1", f"answers/{question_id}"):
        response = client.put(f"/enrollments/{enrollment_id}/{path}", files=_upload(silent))
        assert response.status_code == 422
        assert _error_code(response) == "clip_silent"


def test_finished_enrollment_cannot_be_changed(client: TestClient, settings: Settings) -> None:
    """Once the profile is stored, its recordings can no longer be replaced."""
    enrollment_id = _ready_to_finish(client, settings)
    client.post(f"/enrollments/{enrollment_id}/finish")

    response = _replace_take(client, enrollment_id, 1, NAME_TAKE_HZ[-1])

    assert response.status_code == 404
    assert _error_code(response) == "enrollment_not_found"


def test_duplicate_name_is_refused_at_start(client: TestClient, settings: Settings) -> None:
    """A name already enrolled cannot start a second enrollment."""
    enrollment_id = _ready_to_finish(client, settings)
    client.post(f"/enrollments/{enrollment_id}/finish")

    response = client.post("/enrollments", json={"name": NAME, "language": "en"})

    assert response.status_code == 409
    assert _error_code(response) == "profile_exists"


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"name": "  ", "language": "en"}, "invalid_name"),
        ({"name": NAME, "language": "fr"}, "invalid_language"),
    ],
)
def test_invalid_start_is_refused(client: TestClient, body: dict[str, str], code: str) -> None:
    """An empty name or an unsupported language gets its own error code."""
    response = client.post("/enrollments", json=body)

    assert response.status_code == 422
    assert _error_code(response) == code


def test_unknown_enrollment_is_not_found(client: TestClient) -> None:
    """Every step on an unknown enrollment answers 404."""
    responses = [
        _add_take(client, UNKNOWN_ID, NAME_TAKE_HZ[0]),
        _add_answer(client, UNKNOWN_ID, "q01", ANSWER_HZ[0], "blue"),
        _replace_take(client, UNKNOWN_ID, 1, NAME_TAKE_HZ[0]),
        _replace_answer(client, UNKNOWN_ID, "q01", ANSWER_HZ[0], "blue"),
        client.post(f"/enrollments/{UNKNOWN_ID}/finish"),
    ]

    for response in responses:
        assert response.status_code == 404
        assert _error_code(response) == "enrollment_not_found"


def test_silent_clip_is_refused(client: TestClient) -> None:
    """A clip without speech is refused with its own code."""
    enrollment_id = _start(client)["enrollment_id"]

    response = client.post(
        f"/enrollments/{enrollment_id}/voice", files=_upload(to_wav_bytes(silence(CLIP_S)))
    )

    assert response.status_code == 422
    assert _error_code(response) == "clip_silent"


def test_unreadable_clip_is_refused(client: TestClient) -> None:
    """A file that is not audio is refused as an invalid clip."""
    enrollment_id = _start(client)["enrollment_id"]

    response = client.post(
        f"/enrollments/{enrollment_id}/voice", files={"audio": ("clip.wav", b"no", WAV_TYPE)}
    )

    assert response.status_code == 422
    assert _error_code(response) == "clip_invalid"


def test_too_many_takes_are_refused(client: TestClient, settings: Settings) -> None:
    """A take beyond the configured maximum is refused."""
    enrollment_id = _start(client)["enrollment_id"]
    maximum = settings.speaker.enrollment_takes.max
    for frequency_hz in NAME_TAKE_HZ[:maximum]:
        assert _add_take(client, enrollment_id, frequency_hz).status_code == 200

    response = _add_take(client, enrollment_id, NAME_TAKE_HZ[maximum])

    assert response.status_code == 409
    assert _error_code(response) == "too_many_takes"


def test_unassigned_question_is_refused(client: TestClient) -> None:
    """An answer to a question that was not assigned is refused."""
    started = _start(client)
    unassigned = "not-assigned"

    response = _add_answer(client, started["enrollment_id"], unassigned, ANSWER_HZ[0], "blue")

    assert response.status_code == 422
    assert _error_code(response) == "unknown_question"


def test_finish_without_takes_is_incomplete(client: TestClient) -> None:
    """Finishing before the minimum takes and answers is refused."""
    enrollment_id = _start(client)["enrollment_id"]

    response = client.post(f"/enrollments/{enrollment_id}/finish")

    assert response.status_code == 409
    assert _error_code(response) == "enrollment_incomplete"


def test_endpoints_are_documented(client: TestClient) -> None:
    """Every enrollment endpoint has its tag, summary, description and error responses."""
    schema = client.get("/openapi.json").json()
    operations = {
        ("post", "/enrollments"): "201",
        ("post", "/enrollments/{enrollment_id}/voice"): "200",
        ("put", "/enrollments/{enrollment_id}/voice/{take}"): "200",
        ("post", "/enrollments/{enrollment_id}/answers/{question_id}"): "200",
        ("put", "/enrollments/{enrollment_id}/answers/{question_id}"): "200",
        ("post", "/enrollments/{enrollment_id}/finish"): "201",
    }

    for (method, path), success in operations.items():
        operation = schema["paths"][path][method]
        assert operation["tags"] == ["enrollment"]
        assert operation["summary"]
        assert operation["description"]
        assert success in operation["responses"]
        assert any(status.startswith("4") for status in operation["responses"])


def test_clips_are_uploaded_as_multipart(client: TestClient) -> None:
    """The clip endpoints take the audio as a multipart file, never inside JSON."""
    schema = client.get("/openapi.json").json()

    for method, path in (
        ("post", "/enrollments/{enrollment_id}/voice"),
        ("put", "/enrollments/{enrollment_id}/voice/{take}"),
        ("post", "/enrollments/{enrollment_id}/answers/{question_id}"),
        ("put", "/enrollments/{enrollment_id}/answers/{question_id}"),
    ):
        content = schema["paths"][path][method]["requestBody"]["content"]
        assert list(content) == ["multipart/form-data"]


def _send_every_clip(client: TestClient) -> tuple[str, list[dict[str, object]]]:
    """Add and replace a take and an answer; return the question and the four replies."""
    started = _start(client)
    enrollment_id = started["enrollment_id"]
    question_id = _question_ids(started)[0]
    responses = [
        _add_take(client, enrollment_id, NAME_TAKE_HZ[0]),
        _replace_take(client, enrollment_id, 1, NAME_TAKE_HZ[1]),
        _add_answer(client, enrollment_id, question_id, ANSWER_HZ[0], "Red."),
        _replace_answer(client, enrollment_id, question_id, ANSWER_HZ[1], "Blue."),
    ]
    assert [response.status_code for response in responses] == [200] * len(responses)
    return question_id, [response.json() for response in responses]


def test_replies_have_no_analysis_when_demo_mode_is_off(client: TestClient) -> None:
    """With demo mode off every reply to a clip holds only the fields it always had."""
    question_id, replies = _send_every_clip(client)

    assert replies == [
        {"name_takes": 1},
        {"name_takes": 1},
        {"question_id": question_id},
        {"question_id": question_id},
    ]


def test_replies_carry_the_analysis_when_demo_mode_is_on(client: TestClient) -> None:
    """Demo mode turned on by the admin adds the analysis, nulls included, to every reply."""
    client.put("/admin/demo-mode", json={"enabled": True})

    question_id, replies = _send_every_clip(client)

    nothing: dict[str, str | None] = dict.fromkeys(ANALYSIS_FIELDS)
    assert replies == [
        {"name_takes": 1, "analysis": nothing},
        {"name_takes": 1, "analysis": nothing},
        {"question_id": question_id, "analysis": nothing | {"heard": "Red."}},
        {"question_id": question_id, "analysis": nothing | {"heard": "Blue."}},
    ]
