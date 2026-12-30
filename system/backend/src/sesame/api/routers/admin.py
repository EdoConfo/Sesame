"""Admin endpoints: enrolled users, thresholds, demo mode and Whisper engine.

Each endpoint calls the admin service and turns its result into a response model; every rule
(sorting, validation of thresholds, available engines) lives in the service. Errors are left to
the global handlers of `sesame.api.errors`. Users are deleted by profile identifier, so a claimed
name never appears in a URL and cannot reach the access logs.

The admin is not authenticated: the panel is meant for the local demo only.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Path

from sesame.api.deps import ModelNames, get_admin_service, get_model_names
from sesame.api.errors import ErrorCode, error_responses
from sesame.api.schemas.admin import (
    AdminSettingsResponse,
    AsrEngineRequest,
    AsrEngineResponse,
    DeletedUserResponse,
    DemoModeRequest,
    DemoModeResponse,
    EnrolledUserResponse,
    ModelNamesResponse,
    ThresholdsRequest,
    ThresholdsResponse,
    UserListResponse,
)
from sesame.services.admin import AdminService, Thresholds

router = APIRouter(prefix="/admin")

Service = Annotated[AdminService, Depends(get_admin_service)]


def _thresholds_response(thresholds: Thresholds) -> ThresholdsResponse:
    """Copy the thresholds of the service into their response model.

    Args:
        thresholds: Thresholds returned by the admin service.

    Returns:
        The same values as a response body.
    """
    return ThresholdsResponse(
        t_low=thresholds.t_low,
        t_high=thresholds.t_high,
        t_final=thresholds.t_final,
        t_voice=thresholds.t_voice,
    )


@router.get(
    "/users",
    summary="List enrolled users",
    description=(
        "Returns every enrolled user with the profile identifier, the claimed name decrypted "
        "for display and the preferred language, sorted by name."
    ),
    response_model=UserListResponse,
    responses=error_responses(ErrorCode.DECRYPTION_FAILED, ErrorCode.STORAGE_UNAVAILABLE),
)
def list_users(admin: Service) -> UserListResponse:
    """List the enrolled users.

    Args:
        admin: The admin service of the app.

    Returns:
        Every enrolled user, sorted by name.
    """
    users = [
        EnrolledUserResponse(id=user.id, name=user.name, language=user.language)
        for user in admin.list_users()
    ]
    return UserListResponse(users=users)


@router.delete(
    "/users/{profile_id}",
    summary="Delete an enrolled user",
    description=(
        "Deletes the profile and the stored answers of the user with this identifier, as "
        "returned by `GET /admin/users`. Attempts and lockout state are kept, so deleting a "
        "user does not reset the lock of a name under attack."
    ),
    response_model=DeletedUserResponse,
    responses=error_responses(
        ErrorCode.PROFILE_NOT_FOUND, ErrorCode.INVALID_INPUT, ErrorCode.STORAGE_UNAVAILABLE
    ),
)
def delete_user(
    admin: Service,
    profile_id: Annotated[
        str, Path(description="Identifier of the profile, as returned by `GET /admin/users`.")
    ],
) -> DeletedUserResponse:
    """Delete an enrolled user.

    Args:
        admin: The admin service of the app.
        profile_id: Identifier of the profile to delete.

    Returns:
        The identifier of the deleted profile.
    """
    admin.delete_user(profile_id)
    return DeletedUserResponse(id=profile_id)


@router.get(
    "/settings",
    summary="Read the runtime options",
    description=(
        "Returns the adapter profile, demo mode, the Whisper engine in use with the engines "
        "available on this machine, the step-up and decision thresholds and the names of the "
        "models in use, runtime changes included."
    ),
    response_model=AdminSettingsResponse,
    responses=error_responses(),
)
def read_settings(
    admin: Service, models: Annotated[ModelNames, Depends(get_model_names)]
) -> AdminSettingsResponse:
    """Read the runtime options shown in the admin panel.

    Args:
        admin: The admin service of the app.
        models: Names of the models in use.

    Returns:
        The current options.
    """
    settings = admin.settings
    return AdminSettingsResponse(
        profile=settings.profile,
        demo_mode=settings.demo_mode,
        asr_engine=settings.asr.engine,
        available_engines=list(admin.available_engines()),
        thresholds=_thresholds_response(admin.thresholds()),
        models=ModelNamesResponse.model_validate(models),
    )


@router.put(
    "/asr-engine",
    summary="Switch the Whisper engine",
    description=(
        "Switches the Whisper engine used for new transcriptions, in memory only: a restart "
        "goes back to the engine in the configuration file. `mlx_whisper` runs only on Apple "
        "Silicon."
    ),
    response_model=AsrEngineResponse,
    responses=error_responses(ErrorCode.ENGINE_UNAVAILABLE),
)
def switch_asr_engine(admin: Service, request: AsrEngineRequest) -> AsrEngineResponse:
    """Switch the Whisper engine.

    Args:
        admin: The admin service of the app.
        request: The engine to switch to.

    Returns:
        The engine now in use and the available ones.
    """
    engine = admin.switch_engine(request.engine)
    return AsrEngineResponse(engine=engine, available_engines=list(admin.available_engines()))


@router.put(
    "/demo-mode",
    summary="Turn demo mode on or off",
    description=(
        "Turns demo mode on or off, in memory only: a restart goes back to the value in the "
        "configuration file. With demo mode on, responses show scores, thresholds and checks."
    ),
    response_model=DemoModeResponse,
    responses=error_responses(),
)
def set_demo_mode(admin: Service, request: DemoModeRequest) -> DemoModeResponse:
    """Turn demo mode on or off.

    Args:
        admin: The admin service of the app.
        request: Whether demo mode should be on.

    Returns:
        Demo mode after the change.
    """
    admin.set_demo_mode(request.enabled)
    return DemoModeResponse(enabled=admin.settings.demo_mode)


@router.put(
    "/thresholds",
    summary="Change the thresholds",
    description=(
        "Changes some of `t_low`, `t_high`, `t_final` and `t_voice`, in memory only: a restart "
        "goes back to the values in the configuration file. Thresholds left out keep their "
        "value; if the new values are invalid, nothing changes."
    ),
    response_model=ThresholdsResponse,
    responses=error_responses(ErrorCode.INVALID_THRESHOLDS),
)
def set_thresholds(admin: Service, request: ThresholdsRequest) -> ThresholdsResponse:
    """Change some of the thresholds.

    Args:
        admin: The admin service of the app.
        request: The new thresholds; those left out keep their value.

    Returns:
        The thresholds in use after the change.
    """
    thresholds = admin.set_thresholds(
        t_low=request.t_low,
        t_high=request.t_high,
        t_final=request.t_final,
        t_voice=request.t_voice,
    )
    return _thresholds_response(thresholds)
