# API

HTTP layer of the backend: the FastAPI app, the dependency wiring and the error handlers.
Routers stay thin: they call a service and turn its result into a response model.

| Module | Role |
| --- | --- |
| `main.py` | Builds the app (`create_app`), sets title, version and tag descriptions, serves `GET /health` |
| `deps.py` | Builds the adapters and the services from the settings; the only module of the API that imports adapters |
| `errors.py` | Maps domain, port and service errors to JSON error responses with stable codes |

## Running it

From `system/backend/`:

```bash
uv run fastapi dev src/sesame/api/main.py
```

Swagger UI is at <http://127.0.0.1:8000/docs>, ReDoc at <http://127.0.0.1:8000/redoc> and the
schema at <http://127.0.0.1:8000/openapi.json>. `GET /health` returns the backend version and
the profile in use.

## Wiring

When the app starts, it loads the settings (`SESAME_CONFIG` or `config/default.yaml`) and calls
`build_container`, which builds one instance of every port and the services on top of them. The
resulting `Container` is kept in `app.state` and reached by routers through the dependencies of
`deps.py`. The container keeps no copy of the settings: thresholds, demo mode and the Whisper
engine change at runtime in the admin service, so routers always read them with `get_settings`.

| Dependency | Returns |
| --- | --- |
| `get_settings` | The settings in use, runtime changes included |
| `get_admin_service` | `AdminService` |
| `get_enrollment_service` | `EnrollmentService`, which keeps the enrollments in progress in memory |

The enrollment service receives the question ids loaded at startup by `load_question_pool` from
`config/questions/en.yaml` and `it.yaml`, which checks both files through `domain/questions.py`
and their size against `questions.pool_size`; a malformed pool stops the app at startup with a
`ConfigError`. Questions are assigned with `random.SystemRandom()`. The service keeps the
settings of the startup: it reads only audio limits and numbers of takes and questions, which
the admin panel never changes.

```python
from typing import Annotated

from fastapi import Depends

from sesame.api.deps import get_admin_service
from sesame.services.admin import AdminService


def count_users(admin: Annotated[AdminService, Depends(get_admin_service)]) -> int:
    return len(admin.list_users())
```

- `profile: fake` (the default) uses the deterministic fakes of every port and the in-memory
  stores, so the API runs offline with no model, key or database. Everything is lost when the
  server stops.
- `profile: real` is not wired yet and stops the app at startup with a `WiringError`.
- `mlx_whisper` is offered to the admin panel only on Apple Silicon.

Importing `main.py` loads nothing, so the OpenAPI schema can be exported without a server or
models.

## Errors

Every mapped error becomes a JSON body with a stable code and a fixed English message:

```json
{"code": "profile_not_found", "message": "No enrolled user has this identifier."}
```

| Code | Status | Raised by |
| --- | --- | --- |
| `invalid_input` | 422 | `ModelError` and `InvalidStorageArgumentError`, which can come from request values |
| `internal_error` | 500 | The other domain errors (`StepUpError`, `DecisionError`, `LockoutError`, ...), raised only for values the server builds |
| `audio_invalid` | 422 | `AudioDecodeError` |
| `audio_unusable` | 422 | `SpeakerEncoderError`, `SpoofDetectorError`, `StressDetectorError` |
| `profile_not_found` | 404 | `ProfileNotFoundError` |
| `profile_exists` | 409 | `ProfileExistsError`, and `DuplicateNameError` of the enrollment service |
| `attempt_not_found` | 404 | `AttemptNotFoundError` |
| `storage_unavailable` | 503 | Any other `StorageError` |
| `decryption_failed` | 500 | `DecryptionError` |
| `invalid_thresholds` | 422 | `InvalidThresholdsError` |
| `engine_unavailable` | 409 | `EngineUnavailableError` of the admin service |
| `admin_request_failed` | 400 | Any other `AdminError` |
| `invalid_name` | 422 | `InvalidNameError`: the name is empty once normalized |
| `invalid_language` | 422 | `InvalidLanguageError` |
| `enrollment_not_found` | 404 | `EnrollmentNotFoundError`: unknown or expired enrollment |
| `clip_invalid` | 422 | `InvalidClipError`: unreadable, too long or not scorable |
| `clip_silent` | 422 | `SilentClipError` |
| `clip_too_short` | 422 | `ClipTooShortError` |
| `too_many_takes` | 409 | `TooManyTakesError` |
| `unknown_question` | 422 | `UnknownQuestionError`: the question was not assigned |
| `answer_exists` | 409 | `AnswerExistsError` |
| `duress_answer_exists` | 409 | `DuressAnswerExistsError` |
| `answer_empty` | 422 | `EmptyAnswerError` |
| `duress_matches_answer` | 422 | `DuressMatchesAnswerError` |
| `enrollment_incomplete` | 409 | `IncompleteEnrollmentError` |
| `enrollment_request_failed` | 400 | Any other `EnrollmentError` |
| `configuration_error` | 500 | `ConfigError` |

The handlers are global, so a mapping that suits one endpoint can leak information on another.
`profile_not_found` is right for the admin panel, but during a verification it would tell the
caller that the claimed name is not enrolled before the final decision. The verification service
must therefore never let `ProfileNotFoundError` reach these handlers: it handles an unknown name
itself, so that only the final outcome reveals it.

The message never contains the text of the exception, which may hold a name or a transcript,
and only the error type and code are logged. The frontend shows its own translated text for
each code, so codes are never renamed. When declaring an endpoint, list the codes it can return
with `error_responses(...)` so that they appear in Swagger:

```python
from sesame.api.errors import ErrorCode, error_responses

responses = error_responses(ErrorCode.PROFILE_NOT_FOUND, ErrorCode.STORAGE_UNAVAILABLE)
```
