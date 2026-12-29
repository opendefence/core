"""OpenID Provider values shared by the controller and the REST API."""

import hmac

from opendefence_core.config import get_core_config


def issuer() -> str:
    """The issuer of the OpenID Provider, on the public domain."""
    return f"https://{get_core_config().domain}/api/v3/oidc"


def client_secret(client_id: str) -> str:
    """The OIDC client secret for a client id: its HMAC-SHA256 under the OIDC client key (ADR 0009)."""
    key = get_core_config().oidc_client_key_path.read_bytes()
    # An empty key would make each OIDC client secret public
    if not key:
        raise ValueError("The OIDC client key is empty")
    return hmac.new(key, client_id.encode(), "sha256").hexdigest()
