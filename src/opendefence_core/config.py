"""Configuration shared by the controller and the REST API, from CORE_* environment variables."""

from functools import cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Config(BaseSettings):
    """Instance-wide configuration; both Deployments read it from the core-config ConfigMap."""

    model_config = SettingsConfigDict(env_prefix="CORE_")

    # The public domain, from the package's domain value
    domain: str = Field(min_length=1)
    # First DNS label of the domain, e.g. local-dev; 53 + "#" + a generated User name (user-xxxxx)
    # is the 64-character CN limit of a user certificate
    instance: str = Field(min_length=1, max_length=53)
    # Key that each OIDC client secret is derived from; both Deployments mount it
    oidc_client_key_path: Path = Path("/var/run/secrets/opendefence/oidc-client/key")


@cache
def get_core_config() -> Config:
    """Configuration, read from the environment on first use."""
    return Config()
