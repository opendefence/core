"""Configuration from CORE_CONTROLLER_* environment variables."""

from functools import cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    """Controller configuration; opendefence_core.config holds the settings shared with the API."""

    model_config = SettingsConfigDict(env_prefix="CORE_CONTROLLER_")

    # Service type that opens integration ports, from the package's ports.serviceType value
    port_service_type: Literal["LoadBalancer", "NodePort"] = "LoadBalancer"


@cache
def get_controller_config() -> Config:
    """Configuration, read from the environment on first use."""
    return Config()
