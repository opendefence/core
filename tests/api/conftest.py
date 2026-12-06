"""Fixtures shared by the API tests."""

import pytest
from cloudcoil.errors import ResourceNotFound

from lib_opendefence_core.models.v1alpha1 import User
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
