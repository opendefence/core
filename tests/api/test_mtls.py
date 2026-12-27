"""User certificate authentication, with the User list replaced by a fake."""

import base64
from urllib.parse import quote

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lib_opendefence_core.models.v1alpha1 import Group, Role, User, UserCertificate, UserStatus
from opendefence_core.api import dependencies
from opendefence_core.api.app import app
from opendefence_core.api.lib.uids import compact
from opendefence_core.certificates import certificate_identity
from tests.factories import accept_certificate, make_client_certificate, make_user, uid
from tests.fakes import FakeList


def _header(*certificates: x509.Certificate) -> str:
    """The value Traefik passTLSClientCert sends: URL-escaped, comma-separated base64 DER."""
    return quote(
        ",".join(base64.b64encode(c.public_bytes(serialization.Encoding.DER)).decode() for c in certificates), safe=""
    )


def _certificate(user: User, serial: int = 0x1234) -> x509.Certificate:
    return make_client_certificate(*certificate_identity(user), serial=serial)


@pytest.fixture
def groups(monkeypatch: pytest.MonkeyPatch) -> list[Group]:
    """Groups the API can list."""
    state: list[Group] = []

    async def async_list(cls: type[Group], **kwargs: object) -> FakeList[Group]:
        _ = cls, kwargs
        return FakeList(state)

    monkeypatch.setattr(Group, "async_list", classmethod(async_list))
    return state


@pytest.fixture
def roles(monkeypatch: pytest.MonkeyPatch) -> list[Role]:
    """Roles the API can list."""
    state: list[Role] = []

    async def async_list(cls: type[Role], **kwargs: object) -> FakeList[Role]:
        _ = cls, kwargs
        return FakeList(state)

    monkeypatch.setattr(Role, "async_list", classmethod(async_list))
    return state


async def test_mtls_user_returns_the_certificate_user(users: list[User]) -> None:
    """The accepted certificate authenticates its user; only the first certificate of a chain counts."""
    user, other = make_user("user-alpha"), make_user("user-bravo")
    certificate = _certificate(user)
    accept_certificate(user, certificate)
    users.extend([other, user])
    assert await dependencies.mtls_user(_header(certificate)) is user
    assert await dependencies.mtls_user(_header(certificate, _certificate(other))) is user


async def test_mtls_user_finds_the_user_by_name_after_a_restore(users: list[User]) -> None:
    """The name in the certificate finds the User, also when a restore gave the User a new UID."""
    user = make_user("user-alpha")
    certificate = _certificate(user)
    assert certificate_identity(user)[1] == "urn:opendefence:user:user-alpha"
    accept_certificate(user, certificate)
    assert user.metadata is not None
    user.metadata.uid = uid("restored-user-alpha")
    users.append(user)
    assert await dependencies.mtls_user(_header(certificate)) is user


async def test_mtls_user_rejects_a_name_that_the_lookup_does_not_return(
    users: list[User], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name that resolves to a different User, as a path such as `user-alpha/status` could, is 401."""
    user = make_user("user-alpha")
    accept_certificate(user, _certificate(user))
    users.append(user)

    async def async_get(cls: type[User], name: str, namespace: str | None = None) -> User:
        _ = cls, name, namespace
        return user

    monkeypatch.setattr(User, "async_get", classmethod(async_get))
    common_name, _ = certificate_identity(user)
    forged = make_client_certificate(common_name, "urn:opendefence:user:user-alpha/status")
    accept_certificate(user, forged)
    await _assert_rejected(_header(forged))


async def _assert_rejected(header: str | None) -> None:
    with pytest.raises(HTTPException) as raised:
        await dependencies.mtls_user(header)
    assert raised.value.status_code == 401


async def test_mtls_user_rejects(users: list[User]) -> None:
    """Missing or unreadable certificates, unknown users, and certificates not accepted now are 401."""
    user = make_user("user-alpha")
    accept_certificate(user, _certificate(user))
    users.append(user)
    common_name, _ = certificate_identity(user)
    await _assert_rejected(None)
    await _assert_rejected("not%2Ca%2Ccertificate")
    await _assert_rejected(_header(make_client_certificate(common_name, "urn:example:other")))
    await _assert_rejected(_header(make_client_certificate(common_name, "urn:opendefence:user:")))
    await _assert_rejected(_header(_certificate(make_user("user-ghost"))))
    await _assert_rejected(_header(_certificate(user, serial=0x9999)))
    # Same serial as the accepted certificate, but another key
    await _assert_rejected(_header(_certificate(user)))


def test_me_with_a_client_certificate(users: list[User], groups: list[Group], roles: list[Role]) -> None:
    """GET /users/me answers for the certificate's user; a valid token without a certificate is 401."""
    _ = groups, roles
    user = make_user("user-alpha", callsign="alpha1")
    certificate = _certificate(user)
    accept_certificate(user, certificate)
    users.append(user)
    client = TestClient(app)
    response = client.get("/api/v3/users/me", headers={"X-Forwarded-Tls-Client-Cert": _header(certificate)})
    assert response.status_code == 200
    assert (response.json()["id"], response.json()["callsign"]) == (compact(uid("user-alpha")), "alpha1")
    app.dependency_overrides[dependencies.jwt_user] = lambda: user
    try:
        assert client.get("/api/v3/users/me").status_code == 401
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("direct", "effective", "allowed"),
    [([], ["admin"], True), ([], ["operator"], False), (["admin"], [], False)],
)
async def test_admin_user(direct: list[str], effective: list[str], allowed: bool) -> None:
    """The admin role counts once the controller lists it in the status; any other caller is 403."""
    user = make_user("user-alpha", roles=direct, effective_roles=effective)
    if allowed:
        assert await dependencies.admin_user(user) is user
        return
    with pytest.raises(HTTPException) as raised:
        await dependencies.admin_user(user)
    assert raised.value.status_code == 403


def test_admin_routes_need_admin(groups: list[Group]) -> None:
    """A certificate without the admin role is 403 on admin routes; no certificate is 401."""
    _ = groups
    client = TestClient(app)
    assert client.get("/api/v3/groups").status_code == 401
    app.dependency_overrides[dependencies.mtls_user] = lambda: make_user("user-alpha")
    try:
        assert client.get("/api/v3/groups").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_certificate_lists_mark_the_one_used_to_log_in(users: list[User]) -> None:
    """A user reads their own list, and an admin the list of all users or of one."""
    admin, other = make_user("user-alpha", effective_roles=["admin"]), make_user("user-bravo")
    certificate = _certificate(admin)
    accept_certificate(admin, certificate)
    fingerprint = certificate.fingerprint(hashes.SHA256()).hex()
    assert admin.status is not None
    admin.status.certificates = [
        UserCertificate(name="user-alpha-0", state="Withdrawn", fingerprint="ab"),
        UserCertificate(name="user-alpha-1", state="Issued", fingerprint=fingerprint),
    ]
    other.status = UserStatus(certificates=[UserCertificate(name="user-bravo-0", state="PendingApproval")])
    users.extend([admin, other])
    client = TestClient(app, headers={"X-Forwarded-Tls-Client-Cert": _header(certificate)})

    def read(path: str) -> list[tuple[str, str, bool]]:
        body = client.get(f"/api/v3/{path}").json()
        return [(entry["name"], entry["state"], entry["current"]) for entry in body]

    own = [("user-alpha-0", "Withdrawn", False), ("user-alpha-1", "Issued", True)]
    others = [("user-bravo-0", "PendingApproval", False)]
    assert read("users/me/certificates") == own
    assert read("certificates") == own + others
    assert read(f"certificates?user={compact(uid('user-bravo'))}") == others
