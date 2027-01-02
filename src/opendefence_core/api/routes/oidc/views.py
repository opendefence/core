"""OpenID Provider endpoints. Their JSON is snake_case, as OpenID Connect and RFC 7517 define it."""

from typing import Any

from fastapi import APIRouter
from joserfc.jwk import KeySet

from opendefence_core import oidc
from opendefence_core.api.lib.oidc import ALGORITHM, signing_key
from opendefence_core.config import get_core_config

router = APIRouter(prefix="/oidc", tags=["oidc"])


@router.get("/.well-known/openid-configuration")
async def read_configuration() -> dict[str, Any]:
    """The OpenID Provider metadata (OpenID Connect Discovery 1.0)."""
    issuer = oidc.issuer()
    return {
        "issuer": issuer,
        # On the app domain, because the sign-in needs the user certificate
        "authorization_endpoint": f"https://app.{get_core_config().domain}/api/v3/oidc/authorize",
        "token_endpoint": f"{issuer}/token",
        "jwks_uri": f"{issuer}/jwks",
        "scopes_supported": ["openid", "profile", "groups", "roles"],
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": [ALGORITHM],
        "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post"],
    }


@router.get("/jwks")
async def read_jwks() -> dict[str, Any]:
    """The public key that checks ID tokens, as a JWK Set (RFC 7517)."""
    return dict(KeySet([signing_key()]).as_dict(private=False))
