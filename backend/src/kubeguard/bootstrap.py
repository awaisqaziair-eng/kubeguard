"""Application initialization for the KubeGuard backend."""

import logging
from dataclasses import dataclass

from kubeguard.config import Settings, get_settings
from kubeguard.logging_config import configure_logging

__all__ = ("ApplicationContext", "bootstrap")

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ApplicationContext:
    """Immutable container for initialized application services.

    Attributes:
        settings: Validated application configuration.
    """

    settings: Settings


def bootstrap() -> ApplicationContext:
    """Initialize and return the shared application services.

    Returns:
        An immutable context containing the initialized services.
    """

    settings = get_settings()
    configure_logging(settings.LOG_LEVEL)

    context = ApplicationContext(settings=settings)
    _logger.info("Application initialization completed.")
    return context
