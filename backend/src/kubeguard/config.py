"""Application configuration for the KubeGuard backend."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = ("Settings", "get_settings")


class Settings(BaseSettings):
    """Validated application settings loaded from the environment.

    Attributes:
        APP_NAME: Human-readable service name.
        APP_VERSION: Semantic version of the service.
        DEBUG: Whether application debug mode is enabled.
        HOST: Network interface on which the service listens.
        PORT: TCP port on which the service listens.
        LOG_LEVEL: Minimum severity emitted by application logging.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="",
        case_sensitive=False,
        extra="ignore",
        frozen=True,
        validate_default=True,
    )

    APP_NAME: str = Field(default="KubeGuard API", min_length=1)
    APP_VERSION: str = Field(
        default="0.1.0",
        pattern=r"^\d+\.\d+\.\d+$",
    )
    DEBUG: bool = False
    HOST: str = Field(default="127.0.0.1", min_length=1)
    PORT: int = Field(default=8000, ge=1, le=65_535)
    LOG_LEVEL: Literal["CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"] = "INFO"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide validated application settings.

    Returns:
        The cached application settings instance.
    """

    return Settings()
