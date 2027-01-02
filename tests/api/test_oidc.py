"""OpenID Provider endpoints: the discovery document and the JWK Set."""

import json
import os
from base64 import urlsafe_b64encode
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

import jwt as pyjwt
import pytest
from authlib.oidc.discovery import OpenIDProviderMetadata
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from fastapi.testclient import TestClient

from opendefence_core.api.app import PUBLIC_ROUTES, app
from opendefence_core.api.config import get_api_config

client = TestClient(app)


def _write_key(path: Path) -> rsa.RSAPrivateKey:
    """Write a new RSA key as cert-manager does, in PKCS #1."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.TraditionalOpenSSL, NoEncryption()))
    return key


@pytest.fixture
def signing_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> rsa.RSAPrivateKey:
    """A new signing key in place of the mounted Secret."""
    path = tmp_path / "tls.key"
    monkeypatch.setattr(get_api_config(), "oidc_signing_key_path", path)
    return _write_key(path)


def test_discovery_document() -> None:
    """The document is valid OpenID Provider metadata, and the public domain serves the JWK Set that it names."""
    document = client.get("/api/v3/oidc/.well-known/openid-configuration").json()
    OpenIDProviderMetadata(document).validate()
    assert document["issuer"] == "https://local-dev.opendefence.fi/api/v3/oidc"
    assert document["authorization_endpoint"] == "https://app.local-dev.opendefence.fi/api/v3/oidc/authorize"
    jwks = urlsplit(document["jwks_uri"])
    assert jwks.netloc == "local-dev.opendefence.fi"
    assert ("GET", jwks.path) in PUBLIC_ROUTES


def test_jwks_holds_only_the_public_key(signing_key: rsa.RSAPrivateKey) -> None:
    """The JWK Set has the public half of the signing key. The key id is the RFC 7638 thumbprint."""
    [key] = client.get("/api/v3/oidc/jwks").json()["keys"]
    assert set(key) == {"kty", "n", "e", "kid", "use", "alg"}
    assert (key["kty"], key["use"], key["alg"]) == ("RSA", "sig", "RS256")
    token = pyjwt.encode({"sub": "alpha1"}, signing_key, algorithm="RS256")
    assert pyjwt.decode(token, pyjwt.PyJWK(key).key, algorithms=["RS256"]) == {"sub": "alpha1"}
    thumbprint = sha256(json.dumps({"e": key["e"], "kty": "RSA", "n": key["n"]}, separators=(",", ":")).encode())
    assert key["kid"] == urlsafe_b64encode(thumbprint.digest()).rstrip(b"=").decode()


def test_jwks_follows_a_replaced_key(signing_key: rsa.RSAPrivateKey) -> None:
    """A signing key that replaces the mounted one is served without a restart."""
    _ = signing_key
    path = get_api_config().oidc_signing_key_path
    [old] = client.get("/api/v3/oidc/jwks").json()["keys"]
    modified = path.stat().st_mtime_ns + 1_000_000_000
    _write_key(path)
    os.utime(path, ns=(modified, modified))
    [new] = client.get("/api/v3/oidc/jwks").json()["keys"]
    assert new["kid"] != old["kid"]
