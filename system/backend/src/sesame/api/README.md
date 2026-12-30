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
| `get_model_names` | The names of the models in use, shown by `GET /admin/settings` |
| `get_enrollment_service` | `EnrollmentService`, which keeps the enrollments in progress in memory |
| `get_verification_service` | `VerificationService` on the current settings, which keeps the sessions in memory |

The enrollment service receives the question ids loaded at startup by `load_question_pool` from
`config/questions/en.yaml` and `it.yaml`, which checks both files through `domain/questions.py`
and their size against `questions.pool_size`; a malformed pool stops the app at startup with a
`ConfigError`. Questions are assigned with `random.SystemRandom()`. The service keeps the
settings of the startup: it reads only audio limits and numbers of takes and questions, which
the admin panel never changes. Demo mode does change, so both services also receive a function that
reads its present value from the admin service.

The verification service receives the whole question pool, whose texts it shows and from which
it draws the decoys, and `random.SystemRandom()`. Unlike enrollment, it reads thresholds and
demo mode, which the admin panel changes at runtime, while it keeps the settings it is built
with. The container therefore holds a `VerificationServiceHolder`: `container.verification`
returns the service built on `admin.settings`, and the first request after a runtime change
gets a new service built on the new settings. Every service of the app shares one
`SessionRepository` and one source of randomness, so the sessions in progress survive a change
and continue with the new settings.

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
- `profile: real` uses the real adapters, chosen from the settings as in the table below. Every
  model is loaded once, when the app starts, so a missing file stops the app at startup instead
  of failing the first verification.
- `mlx_whisper` is offered to the admin panel only on Apple Silicon.

| Port | Real adapter |
| --- | --- |
| Decoder, VAD | `SoundfileAudioDecoder` (WebM needs `ffmpeg`), `SileroVoiceActivityDetector` |
| Speaker | `speaker.encoder`: `ecapa` (`EcapaSpeakerEncoder`) or `gmm_ubm` (`GmmUbmSpeakerEncoder`, reading `<models_dir>/ubm/ubm.npz`) |
| ASR | Every engine available here (`faster_whisper`, plus `mlx_whisper` on Apple Silicon) with the model `asr.model`, used as `asr.engine` says |
| Anti-spoofing, prosody | `AasistSpoofDetector`, `EgemapsStressDetector` |
| Crypto | Fernet ciphers and HMAC name keyer on `SESAME_ENCRYPTION_KEY`, scrypt hasher with `security.scrypt` |
| Storage | `storage.backend`: `memory` (lost when the server stops) or `supabase` (`SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`) |

The weights are read from `paths.models_dir` (or `SESAME_MODELS_DIR`) and never downloaded by
the app. The variables are read from the environment of the server process, so export them
before starting it. If something is missing, the app stops at startup with a `WiringError`
whose message says what is missing and how to get it:

- a model: its name and the `scripts/download_models.py --only <model>` command (the UBM is
  trained with `system/experiments/train_ubm.py` instead);
- a library: `uv sync --all-extras`;
- the encryption key or the Supabase variables: their names.

There is no fallback between engines: `asr.engine: mlx_whisper` on a computer that is not an
Apple Silicon Mac stops the app with the message of `EngineUnavailableError`, rather than
silently transcribing with faster-whisper.

The Whisper engine can be switched from the admin panel while the server runs. With the real
profile, every engine that can run here is loaded once at startup, the configured one first,
and `adapters.transcriber` is an `EngineRoutedTranscriber` that sends each transcription to the
engine of the current settings (`admin.settings.asr.engine`). A switch therefore applies to the
next transcription and never loads a model during a request. The admin panel offers only the
engines of `available_engines()`, so an engine that cannot run here is never loaded, offered or
used; a transcription asking for an engine that was not loaded raises `EngineNotLoadedError`
instead of using another one. With the fake profile one fake transcriber stands for every
engine, so a switch changes the settings only.

### Intel Macs

On Intel Macs, torch and faster-whisper each bring their own OpenMP runtime, and a process that
starts both aborts (`OMP: Error #15`) or, once that is allowed, crashes when the Whisper model is
built after a torch model. With the real profile on an Intel Mac, `build_real_adapters`
therefore sets `KMP_DUPLICATE_LIB_OK=TRUE` unless it is already set, and every Whisper engine is
loaded before Silero, ECAPA and AASIST on every machine. Nothing else changes on Windows and Apple
Silicon. Intel Macs have limits of their own:

- every model runs on the CPU, with no GPU and no `mlx_whisper`;
- transcription is slow: an enrollment answer takes about 11 seconds on an i7-8559U.

Importing `main.py` loads nothing, so the OpenAPI schema can be exported without a server or
models.

## Demo mode

With demo mode on, the reply to every clip of `/sessions` and `/enrollments`, replacements included,
carries an `analysis` object, and the digits step also a `demo` object with the details of the
decision. The services decide whether to give them; the routers only copy them. With demo mode off
the two fields are left out, not sent as null. Inside `analysis` every field is always present, null
when the step does not compute it (see the README of `services/`).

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
| `invalid_language` | 422 | `InvalidLanguageError` of the enrollment and of the verification service |
| `enrollment_not_found` | 404 | `EnrollmentNotFoundError`: unknown or expired enrollment |
| `clip_invalid` | 422 | `InvalidClipError` of either service: unreadable, too long or not scorable |
| `clip_silent` | 422 | `SilentClipError` of either service |
| `clip_too_short` | 422 | `ClipTooShortError` of either service |
| `too_many_takes` | 409 | `TooManyTakesError` |
| `take_not_found` | 404 | `TakeNotFoundError`: the name take to replace was never sent |
| `unknown_question` | 422 | `UnknownQuestionError`: the question was not assigned |
| `answer_exists` | 409 | `AnswerExistsError` |
| `answer_not_found` | 404 | `AnswerNotFoundError`: the question to answer again has no answer yet |
| `answer_empty` | 422 | `EmptyAnswerError` |
| `enrollment_incomplete` | 409 | `IncompleteEnrollmentError` |
| `enrollment_request_failed` | 400 | Any other `EnrollmentError` |
| `session_not_found` | 404 | `SessionNotFoundError`: unknown verification session |
| `session_expired` | 410 | `SessionExpiredError`: the session ran out of time and was removed |
| `step_out_of_order` | 409 | `NameAlreadySubmittedError`, `NameNotSubmittedError`, `NoQuestionPendingError`, `QuestionsNotDoneError`, `NoChallengePendingError`, `DigitsAlreadySubmittedError` |
| `name_not_recognized` | 422 | `NameNotRecognizedError`: the name can be said again |
| `answer_not_recognized` | 422 | `AnswerNotRecognizedError`: the answer can be given again in time |
| `digits_not_recognized` | 422 | `DigitsNotRecognizedError`: the digits can be repeated again in time |
| `name_locked` | 423 | `NameLockedError`: the same response for every locked name, without the end of the lock |
| `verification_request_failed` | 400 | Any other `VerificationError` |
| `configuration_error` | 500 | `ConfigError`, and `InvalidPoolError` of the verification service |

The handlers are global, so a mapping that suits one endpoint can leak information on another.
`profile_not_found` is right for the admin panel, but during a verification it would tell the
caller that the claimed name is not enrolled before the final decision. The verification service
must therefore never let `ProfileNotFoundError` reach these handlers: it handles an unknown name
itself, so that only the final outcome reveals it. The codes of the verification service follow
the same rule: none depends on whether the claimed name is enrolled, and `name_locked` is
returned alike for enrolled and unknown names.

The message never contains the text of the exception, which may hold a name or a transcript,
and only the error type and code are logged. The frontend shows its own translated text for
each code, so codes are never renamed. When declaring an endpoint, list the codes it can return
with `error_responses(...)` so that they appear in Swagger:

```python
from sesame.api.errors import ErrorCode, error_responses

responses = error_responses(ErrorCode.PROFILE_NOT_FOUND, ErrorCode.STORAGE_UNAVAILABLE)
```
