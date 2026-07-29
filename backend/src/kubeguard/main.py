"""FastAPI application entry point for the KubeGuard backend."""

from typing import Annotated, Final, Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel

from kubeguard.bootstrap import ApplicationContext, bootstrap

__all__ = ("app",)

_APPLICATION_DESCRIPTION: Final[str] = (
    "Backend API for the KubeGuard autonomous Kubernetes penetration testing framework."
)


class HealthResponse(BaseModel):
    """Response returned by the service health endpoint.

    Attributes:
        status: Current availability status of the service.
        service: Human-readable service name.
        version: Current service version.
    """

    status: Literal["healthy"]
    service: str
    version: str


_application_context: Final[ApplicationContext] = bootstrap()

app = FastAPI(
    title=_application_context.settings.APP_NAME,
    version=_application_context.settings.APP_VERSION,
    description=_APPLICATION_DESCRIPTION,
)


def get_application_context() -> ApplicationContext:
    """Provide the initialized application context.

    Returns:
        The immutable application context created during startup.
    """

    return _application_context


@app.get(
    "/health",
    response_model=HealthResponse,
    summary="Check service health",
    tags=["Health"],
)
def health_check(
    context: Annotated[ApplicationContext, Depends(get_application_context)],
) -> HealthResponse:
    """Return the current service health.

    Args:
        context: Initialized application services supplied by FastAPI.

    Returns:
        The healthy service status and identifying metadata.
    """

    return HealthResponse(
        status="healthy",
        service=context.settings.APP_NAME,
        version=context.settings.APP_VERSION,
    )
