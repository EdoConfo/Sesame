"""Request and response bodies of the admin endpoints.

Claimed names appear only in response bodies, never in a path or a query string, so they cannot
reach the access logs of the server.
"""

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from sesame.config import AsrEngine, Language, Profile

_PROFILE_ID_EXAMPLE = "3f2b8c1e-7d4a-4e6b-9a51-0c8d2e7f4b19"
# Shared by the model names and the settings that carry them, so the two examples agree.
_MODELS_EXAMPLE: dict[str, JsonValue] = {
    "speaker": "ecapa-tdnn-voxceleb",
    "asr": "faster-whisper-large-v3",
    "antispoof": "aasist-asvspoof2019-la",
    "prosody": "egemaps-v02",
}


class EnrolledUserResponse(BaseModel):
    """An enrolled user as shown in the admin list."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"id": _PROFILE_ID_EXAMPLE, "name": "mario rossi", "language": "it"}
        }
    )

    id: str = Field(description="Identifier of the profile; pass it to delete the user.")
    name: str = Field(description="Normalized claimed name, decrypted only to be shown here.")
    language: Language = Field(description="Preferred language of the user: `en` or `it`.")


class UserListResponse(BaseModel):
    """Every enrolled user."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "users": [{"id": _PROFILE_ID_EXAMPLE, "name": "mario rossi", "language": "it"}]
            }
        }
    )

    users: list[EnrolledUserResponse] = Field(
        description="Enrolled users sorted by name; empty if nobody is enrolled."
    )


class DeletedUserResponse(BaseModel):
    """Confirmation that a user was deleted."""

    model_config = ConfigDict(json_schema_extra={"example": {"id": _PROFILE_ID_EXAMPLE}})

    id: str = Field(description="Identifier of the deleted profile.")


class ThresholdsResponse(BaseModel):
    """Thresholds of the step-up and of the final decision."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"t_low": 0.35, "t_high": 0.7, "t_final": 0.55, "t_voice": 0.5}
        }
    )

    t_low: float = Field(
        description="Identity score on the name below which the most questions are asked."
    )
    t_high: float = Field(
        description="Identity score on the name at or above which the fewest questions are asked."
    )
    t_final: float = Field(description="Fused identity score needed to accept.")
    t_voice: float = Field(
        description="Voice score needed to accept, checked on its own before the fusion, in (0, 1]."
    )


class ThresholdsRequest(BaseModel):
    """New thresholds; those left out keep their current value."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"example": {"t_low": 0.3, "t_high": 0.75}},
    )

    t_low: float | None = Field(
        default=None,
        description="New lower step-up threshold; must not exceed `t_high`.",
    )
    t_high: float | None = Field(
        default=None,
        description="New upper step-up threshold; must not be below `t_low`.",
    )
    t_final: float | None = Field(
        default=None,
        description="New threshold on the fused identity score.",
    )
    t_voice: float | None = Field(
        default=None,
        description="New threshold on the voice score alone; must be in (0, 1].",
    )


class DemoModeRequest(BaseModel):
    """Whether demo mode should be on."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {"enabled": True}})

    enabled: bool = Field(
        description="True to show scores, thresholds and checks in the responses."
    )


class DemoModeResponse(BaseModel):
    """Demo mode after the change."""

    model_config = ConfigDict(json_schema_extra={"example": {"enabled": True}})

    enabled: bool = Field(description="Whether responses show scores, thresholds and checks.")


class AsrEngineRequest(BaseModel):
    """Whisper engine to use for new transcriptions."""

    model_config = ConfigDict(
        extra="forbid", json_schema_extra={"example": {"engine": "faster_whisper"}}
    )

    engine: AsrEngine = Field(
        description="Engine to switch to; `mlx_whisper` runs only on Apple Silicon."
    )


class AsrEngineResponse(BaseModel):
    """Whisper engine after the change."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"engine": "faster_whisper", "available_engines": ["faster_whisper"]}
        }
    )

    engine: AsrEngine = Field(description="Engine now used for new transcriptions.")
    available_engines: list[AsrEngine] = Field(
        description="Engines that can run on this machine, sorted by name."
    )


class ModelNamesResponse(BaseModel):
    """Names of the models in use."""

    model_config = ConfigDict(from_attributes=True, json_schema_extra={"example": _MODELS_EXAMPLE})

    speaker: str = Field(description="Speaker encoder that scores the voice.")
    asr: str = Field(description="Speech recognizer of the Whisper engine in use.")
    antispoof: str = Field(description="Detector of replayed and synthetic voices.")
    prosody: str = Field(description="Detector of stress in the voice.")


class AdminSettingsResponse(BaseModel):
    """Runtime options shown in the admin panel."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "profile": "fake",
                "demo_mode": False,
                "asr_engine": "faster_whisper",
                "available_engines": ["faster_whisper"],
                "thresholds": {
                    "t_low": 0.35,
                    "t_high": 0.7,
                    "t_final": 0.55,
                    "t_voice": 0.5,
                },
                "models": _MODELS_EXAMPLE,
            }
        }
    )

    profile: Profile = Field(
        description="Adapters in use: `fake` for the test ones, `real` for the models."
    )
    demo_mode: bool = Field(description="Whether responses show scores, thresholds and checks.")
    asr_engine: AsrEngine = Field(description="Whisper engine used for new transcriptions.")
    available_engines: list[AsrEngine] = Field(
        description="Engines that can run on this machine, sorted by name."
    )
    thresholds: ThresholdsResponse = Field(
        description="Current thresholds, runtime changes included."
    )
    models: ModelNamesResponse = Field(
        description="Names of the models in use; those of the test adapters with `fake`."
    )
