"""OpenID Provider values shared by the controller and the REST API."""

from pathlib import Path

import pytest

from opendefence_core import oidc


def test_issuer_is_on_the_public_domain() -> None:
    """The issuer is the OIDC path of the API on <domain>."""
    assert oidc.issuer() == "https://local-dev.opendefence.fi/api/v3/oidc"


def test_client_secret_is_the_keyed_hash_of_the_client_id(oidc_client_key: Path) -> None:
    """The same key and client id always give the same secret. Another client or another key gives another one."""
    secret = oidc.client_secret("tak")
    assert secret == "3db0e56ce70fade7a47cfb248b362c2dfd90e44815571c620ae1f7774b7fe60e"  # pragma: allowlist secret
    assert oidc.client_secret("tak") == secret
    assert oidc.client_secret("matrix") != secret

    oidc_client_key.write_bytes(b"other-key")
    with_other_key = oidc.client_secret("tak")
    assert with_other_key != secret


def test_client_secret_needs_a_key(oidc_client_key: Path) -> None:
    """An empty key file is refused: its OIDC client secrets would be public."""
    oidc_client_key.write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        oidc.client_secret("tak")
