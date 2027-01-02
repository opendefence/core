"""User certificate authentication, with the User list replaced by a fake."""

import base64
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import quote

import pytest
from cloudcoil.apimachinery import ObjectMeta
from cloudcoil.models.cert_manager.v1 import CertificateRequest, CertificateRequestStatus, Condition
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from fastapi import HTTPException
from fastapi.testclient import TestClient

from lib_opendefence_core.models.v1alpha1 import Group, Role, User, UserCertificate, UserStatus
from opendefence_core.api import dependencies
from opendefence_core.api.app import app
from opendefence_core.api.lib import certificate_requests
from opendefence_core.api.lib.codes import approval_code
from opendefence_core.api.lib.uids import compact
from opendefence_core.certificates import certificate_identity, is_approved
from opendefence_core.naming import CLIENT_CERT_NAMESPACE, USER_LABEL
from tests.factories import accept_certificate, make_client_certificate, make_user, uid
from tests.fakes import FakeClient, FakeList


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


def _logged_in(users: list[User], role: str) -> TestClient:
    """A client logged in as user-alpha with user-alpha-1. The certificates of user-bravo are in every state."""
    caller, other = make_user("user-alpha", effective_roles=[role]), make_user("user-bravo")
    certificate = _certificate(caller)
    accept_certificate(caller, certificate)
    fingerprint = certificate.fingerprint(hashes.SHA256()).hex()
    assert caller.status is not None
    caller.status.certificates = [
        UserCertificate(name="user-alpha-0", label="phone", state="Issued", serial="a0", fingerprint="ab"),
        UserCertificate(name="user-alpha-1", label="phone", state="Issued", serial="a1", fingerprint=fingerprint),
    ]
    other.status = UserStatus(
        certificates=[
            UserCertificate(name="user-bravo-0", label="phone", state="Withdrawn", serial="b0"),
            UserCertificate(name="user-bravo-1", label="phone", state="Issued", serial="b1"),
            UserCertificate(name="user-bravo-2", label="phone", state="Issuing"),
            UserCertificate(name="user-bravo-3", label="phone", state="PendingApproval"),
        ]
    )
    users.extend([caller, other])
    return TestClient(app, headers={"X-Forwarded-Tls-Client-Cert": _header(certificate)})


def test_certificate_lists(users: list[User]) -> None:
    """A user reads their own list, and an admin the list of all users or of one."""
    client = _logged_in(users, "admin")

    def read(path: str) -> list[tuple[str, bool]]:
        return [(entry["name"], entry["current"]) for entry in client.get(f"/api/v3/{path}").json()]

    own = [("user-alpha-0", False), ("user-alpha-1", True)]
    others = [(f"user-bravo-{index}", False) for index in range(4)]
    assert read("users/me/certificates") == own
    assert read("certificates") == own + others
    assert read(f"certificates?user={compact(uid('user-bravo'))}") == others


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch, jwt_key: object) -> FakeClient[CertificateRequest]:
    """The request of each certificate that is not withdrawn. The one of user-bravo-3 waits for approval."""
    _ = jwt_key
    approved = CertificateRequestStatus(conditions=[Condition(type="Approved", status="True")])
    names = ["user-alpha-0", "user-alpha-1", "user-bravo-1", "user-bravo-2", "user-bravo-3"]
    fake = FakeClient(
        CertificateRequest(
            metadata=ObjectMeta(
                name=name,
                namespace=CLIENT_CERT_NAMESPACE,
                labels={USER_LABEL: name.rsplit("-", 1)[0]},
                uid=uid(name),
                resource_version="1",
            ),
            status=None if name == "user-bravo-3" else approved,
        )
        for name in names
    )
    config = SimpleNamespace(async_client_for=AsyncMock(return_value=fake))
    monkeypatch.setattr(certificate_requests, "context", SimpleNamespace(active_config=config))

    async def async_list(namespace: str, label_selector: str) -> FakeList[CertificateRequest]:
        found = await fake.list(namespace, label_selector=label_selector)
        return FakeList([request.model_copy(deep=True) async for request in found])

    async def async_update_status(self: CertificateRequest) -> CertificateRequest:
        return await fake.update_status(self)

    monkeypatch.setattr(CertificateRequest, "async_list", async_list)
    monkeypatch.setattr(CertificateRequest, "async_update_status", async_update_status)
    return fake


@pytest.mark.parametrize(
    ("role", "name", "status"),
    [
        ("medic", "user-alpha-0", 204),
        ("medic", "user-alpha-1", 409),  # The login
        ("medic", "user-bravo-1", 404),
        ("admin", "user-alpha-1", 409),  # The login
        ("admin", "user-bravo-1", 204),
        ("admin", "user-bravo-2", 409),  # Approved, not issued yet
        ("admin", "user-bravo-3", 204),
        ("admin", "user-bravo-4", 404),
    ],
)
def test_withdraw(
    users: list[User], requests: FakeClient[CertificateRequest], role: str, name: str, status: int
) -> None:
    """A user withdraws their own certificates and an admin any, but never the one they are logged in with."""
    client = _logged_in(users, role)
    assert client.post(f"/api/v3/certificates/{name}/withdraw").status_code == status
    assert requests.deleted == ([(CLIENT_CERT_NAMESPACE, name)] if status == 204 else [])


def test_withdraw_again_changes_nothing(users: list[User], requests: FakeClient[CertificateRequest]) -> None:
    assert _logged_in(users, "admin").post("/api/v3/certificates/user-bravo-0/withdraw").status_code == 204
    assert requests.deleted == []


def test_withdraw_refuses_a_request_that_changed(
    users: list[User], requests: FakeClient[CertificateRequest], monkeypatch: pytest.MonkeyPatch
) -> None:
    """For example, an admin approves it between the read and the delete."""
    old = [request.model_copy(deep=True) for request in requests._objects.values()]
    monkeypatch.setattr(CertificateRequest, "async_list", AsyncMock(return_value=FakeList(old)))
    for request in requests._objects.values():
        assert request.metadata is not None
        request.metadata.resource_version = "2"
    assert _logged_in(users, "admin").post("/api/v3/certificates/user-bravo-3/withdraw").status_code == 409
    assert requests.deleted == []


def _code(name: str) -> str:
    """The code that the device of this request shows."""
    return approval_code(CertificateRequest(metadata=ObjectMeta(uid=uid(name))))


@pytest.mark.parametrize(
    ("role", "case"),
    [
        ("admin", ("user-bravo-3", "user-bravo-3", 204)),
        ("admin", ("user-bravo-3", "user-bravo-2", 403)),  # The code of another request
        ("admin", ("user-bravo-3", None, 403)),
        ("medic", ("user-bravo-3", "user-bravo-3", 403)),
        ("admin", ("user-bravo-0", "user-bravo-0", 409)),  # Withdrawn
        ("admin", ("user-bravo-4", "user-bravo-4", 404)),
        ("admin", ("user-bravo-2", "user-bravo-2", 204)),  # Approved already
    ],
)
async def test_approve(
    users: list[User], requests: FakeClient[CertificateRequest], role: str, case: tuple[str, str | None, int]
) -> None:
    """Only an admin approves, and only the request whose device showed the code."""
    name, shown, status = case
    client = _logged_in(users, role)
    users[1].spec.approved_at = datetime.now(UTC)
    code = _code(shown) if shown else "\u00e4"
    response = client.post(f"/api/v3/certificates/{name}/approve", json={"approvalCode": code})
    assert response.status_code == status
    waiting = await requests.get("user-bravo-3", CLIENT_CERT_NAMESPACE)
    assert is_approved(waiting) == (status == 204 and name == "user-bravo-3")


@pytest.mark.parametrize("revoked", [False, True])
async def test_approve_needs_an_active_user(
    users: list[User], requests: FakeClient[CertificateRequest], revoked: bool
) -> None:
    """The approval of a certificate does not replace the approval of the user."""
    client = _logged_in(users, "admin")
    if revoked:
        users[1].spec.approved_at = users[1].spec.revoked_at = datetime.now(UTC)
    code = _code("user-bravo-3")
    response = client.post("/api/v3/certificates/user-bravo-3/approve", json={"approvalCode": code})
    assert response.status_code == 409
    assert not is_approved(await requests.get("user-bravo-3", CLIENT_CERT_NAMESPACE))
