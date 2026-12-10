"""FastAPI app of the Sesame backend.

Start it from `system/backend/` with `uv run fastapi dev src/sesame/api/main.py`: Swagger UI
is served at `/docs` and ReDoc at `/redoc`. The settings are loaded and the adapters built once,
when the app starts, so importing this module (for example to export the OpenAPI schema) needs
no model and no configuration file.
"""

import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import Annotated, Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel, ConfigDict, Field

from sesame.api.deps import build_container, get_settings
from sesame.api.errors import register_error_handlers
from sesame.api.routers import admin, enrollment, verification
from sesame.config import Profile, Settings, load_settings

logger = logging.getLogger(__name__)

API_TITLE = "Sesame"
API_DESCRIPTION = (
    "Voice biometric verification resistant to replay, synthetic voices and coercion. "
    "A user claims an identity by saying name and surname, answers one to three personal "
    "questions and repeats a one-time digit sequence; the decision is revealed only at the end."
)
API_VERSION = version("sesame")

HEALTH_TAG = "health"
ENROLLMENT_TAG = "enrollment"
VERIFICATION_TAG = "verification"
ADMIN_TAG = "admin"

OPENAPI_TAGS: list[dict[str, str]] = [
    {"name": HEALTH_TAG, "description": "Liveness of the server and the profile in use."},
    {
        "name": ENROLLMENT_TAG,
        "description": "Enroll a user: name takes, assigned questions and prosodic baseline.",
    },
    {
        "name": VERIFICATION_TAG,
        "description": "Verify a claimed identity: name, step-up questions and digit challenge.",
    },
    {
        "name": ADMIN_TAG,
        "description": "Enrolled users, thresholds, demo mode and Whisper engine of the demo.",
    },
]


class HealthResponse(BaseModel):
    """State of the server."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"status": "ok", "version": "0.1.0", "profile": "fake"}}
    )

    status: Literal["ok"] = Field(description="Always `ok` when the server answers.")
    version: str = Field(description="Version of the backend package.")
    profile: Profile = Field(
        description="Adapters in use: `fake` for the test ones, `real` for the models."
    )


def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Report that the server is up and which adapters it runs on.

    Args:
        settings: Current settings of the app.

    Returns:
        The state of the server.
    """
    return HealthResponse(status="ok", version=API_VERSION, profile=settings.profile)


def create_app(settings_loader: Callable[[], Settings] = load_settings) -> FastAPI:
    """Build the app; settings and adapters are created when it starts.

    Args:
        settings_loader: Returns the settings at startup; by default they are read from
            `SESAME_CONFIG` or `config/default.yaml`.

    Returns:
        The FastAPI app with its error handlers and routes.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        """Build the container once at startup and drop it at shutdown."""
        app.state.container = build_container(settings_loader())
        logger.info("Sesame API started.")
        yield
        app.state.container = None

    app = FastAPI(
        title=API_TITLE,
        description=API_DESCRIPTION,
        version=API_VERSION,
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
    )
    register_error_handlers(app)
    app.add_api_route(
        "/health",
        health,
        methods=["GET"],
        tags=[HEALTH_TAG],
        summary="Check the server",
        description="Returns `ok`, the backend version and whether fake or real adapters run.",
        response_model=HealthResponse,
    )
    app.include_router(enrollment.router, tags=[ENROLLMENT_TAG])
    app.include_router(verification.router, tags=[VERIFICATION_TAG])
    app.include_router(admin.router, tags=[ADMIN_TAG])
    return app


app = create_app()
