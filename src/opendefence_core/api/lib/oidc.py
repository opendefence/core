"""OpenID Provider: the mounted key that signs ID tokens."""

from functools import lru_cache
from pathlib import Path

from joserfc.jwk import RSAKey

from opendefence_core.api.config import get_api_config

ALGORITHM = "RS256"


def signing_key() -> RSAKey:
    """The mounted RSA key, loaded again when the file changes. Its key id is its RFC 7638 thumbprint."""
    path = get_api_config().oidc_signing_key_path
    return _load(path, path.stat().st_mtime_ns)


# A load checks the RSA key, which takes tens of milliseconds
@lru_cache(maxsize=1)
def _load(path: Path, _modified: int) -> RSAKey:
    key = RSAKey.import_key(path.read_bytes(), {"use": "sig", "alg": ALGORITHM})
    key.ensure_kid()
    return key
