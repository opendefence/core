"""Fixtures shared by the API tests."""

from pathlib import Path

import pytest
from cloudcoil.errors import ResourceNotFound
from cryptography.hazmat.primitives.asymmetric import ec

from lib_opendefence_core.models.v1alpha1 import User
from opendefence_core.api.config import get_api_config
from opendefence_core.api.lib import jwt as api_jwt
from tests.factories import write_key
from tests.fakes import FakeList


@pytest.fixture
def users(monkeypatch: pytest.MonkeyPatch) -> list[User]:
    """Users the API can list and get by name."""
    state: list[User] = []

    async def async_list(cls: type[User], **kwargs: object) -> FakeList[User]:
        _ = cls, kwargs
        return FakeList(state)

    async def async_get(cls: type[User], name: str, namespace: str | None = None) -> User:
        _ = cls, namespace
        found = next((user for user in state if user.name == name), None)
        if found is None:
            raise ResourceNotFound(name)
        return found

    monkeypatch.setattr(User, "async_list", classmethod(async_list))
    monkeypatch.setattr(User, "async_get", classmethod(async_get))
    return state


@pytest.fixture
def jwt_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ec.EllipticCurvePrivateKey:
    """A fresh ES256 signing key in place of the mounted Secret."""
    key = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "tls.key"
    write_key(path, key)
    monkeypatch.setattr(get_api_config(), "jwt_key_path", path)
    monkeypatch.setattr(api_jwt, "_signing_key", api_jwt.SigningKey())
    return key
