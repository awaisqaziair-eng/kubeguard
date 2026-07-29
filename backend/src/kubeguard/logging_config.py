"""Logging configuration for the KubeGuard backend."""

import logging
from typing import Final

__all__ = ("configure_logging",)

_CONSOLE_HANDLER_NAME: Final[str] = "kubeguard.console"
_LOG_FORMAT: Final[str] = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
_DATE_FORMAT: Final[str] = "%Y-%m-%dT%H:%M:%S%z"
_SUPPORTED_LOG_LEVELS: Final[tuple[str, ...]] = (
    "CRITICAL",
    "ERROR",
    "WARNING",
    "INFO",
    "DEBUG",
)


def configure_logging(log_level: str) -> None:
    """Configure the root logger with a reusable console handler.

    Args:
        log_level: Minimum severity to emit. The value is case-insensitive.

    Raises:
        ValueError: If ``log_level`` is not a supported logging level.
    """

    normalized_level = log_level.strip().upper()
    if normalized_level not in _SUPPORTED_LOG_LEVELS:
        supported_levels = ", ".join(_SUPPORTED_LOG_LEVELS)
        raise ValueError(
            f"Unsupported log level {log_level!r}. Expected one of: {supported_levels}."
        )

    numeric_level = logging.getLevelNamesMapping()[normalized_level]
    formatter = logging.Formatter(fmt=_LOG_FORMAT, datefmt=_DATE_FORMAT)
    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)

    for handler in root_logger.handlers:
        if handler.get_name() == _CONSOLE_HANDLER_NAME:
            handler.setLevel(numeric_level)
            handler.setFormatter(formatter)
            return

    console_handler = logging.StreamHandler()
    console_handler.set_name(_CONSOLE_HANDLER_NAME)
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)
