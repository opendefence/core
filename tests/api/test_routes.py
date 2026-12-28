"""REST API endpoints, with Kubernetes access replaced by fakes."""

import base64
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from cloudcoil.apimachinery import ObjectMeta
from cloudcoil.errors import ResourceConflict
from cloudcoil.models.cert_manager.v1 import CertificateRequest, CertificateRequestStatus
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from lib_opendefence_core.models.v1alpha1 import Invite, User, UserCertificate, UserStatus
from opendefence_core.api.app import app
from opendefence_core.api.dependencies import jwt_user
from opendefence_core.api.lib.codes import approval_code
from opendefence_core.api.lib.invites import InviteNotRedeemable
from opendefence_core.api.lib.jwt import Token
from opendefence_core.api.lib.uids import compact
from opendefence_core.api.lib.users import CallsignTaken
from opendefence_core.api.routes.enrollment import views as enrollment_views
from opendefence_core.api.routes.health import views as health_views
from opendefence_core.certificates import certificate_identity
from tests.factories import accept_certificate, make_client_certificate, make_invite, make_user, uid
from tests.fakes import FakeList

client = TestClient(app)


def _user(callsign: str = "alpha1", approved: bool = False) -> User:
    return make_user(callsign, callsign=callsign, approved_at=datetime.now(UTC) if approved else None)


def _token() -> Token:
    return Token(access_token="token", expires_at=datetime.now(UTC) + timedelta(hours=1))


@pytest.fixture
def as_user(jwt_key: object) -> Iterator[None]:
    """Authenticate requests as alpha1."""
    _ = jwt_key
    app.dependency_overrides[jwt_user] = lambda: _user(approved=True)
    yield
    app.dependency_overrides.clear()


def test_health() -> None:
    """The public summary names the instance."""
    response = client.get("/api/v3/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "instance": "local-dev", "domain": "local-dev.opendefence.fi"}


def test_probes_are_not_versioned() -> None:
    """Probes answer at the root, not under the versioned API."""
    assert client.get("/healthz").status_code == 200
    assert client.get("/api/v3/healthz").status_code == 404
    assert client.get("/api/v3/readyz").status_code == 404


def test_readiness_follows_the_signing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Readiness tracks the mounted key. Liveness ignores it."""

    def missing() -> None:
        raise OSError("no such file")

    monkeypatch.setattr(health_views, "load_key", lambda: None)
    assert client.get("/readyz").status_code == 200
    monkeypatch.setattr(health_views, "load_key", missing)
    assert client.get("/readyz").status_code == 503
    assert client.get("/healthz").status_code == 200


def test_docs_under_api() -> None:
    """Docs and OpenAPI are served under /api, where Traefik routes."""
    assert client.get("/api/docs").status_code == 200
    assert client.get("/api/openapi.json").status_code == 200


@pytest.mark.parametrize(("invite", "valid"), [(make_invite(), True), (None, False)])
def test_check(monkeypatch: pytest.MonkeyPatch, invite: Invite | None, valid: bool) -> None:
    """Check reports whether the code can be redeemed."""

    async def find_invite(code: str) -> Invite | None:
        assert code == "CODE1234"
        return invite

    monkeypatch.setattr(enrollment_views, "find_invite", find_invite)
    response = client.post("/api/v3/enrollment/check", json={"code": "CODE1234"})
    assert response.status_code == 200
    assert response.json() == {"valid": valid}


@pytest.mark.usefixtures("jwt_key")
def test_enroll(monkeypatch: pytest.MonkeyPatch) -> None:
    """Enrolling returns the pending status and a token."""

    async def redeem(code: str, callsign: str) -> User:
        _ = code
        return _user(callsign)

    def issue(user: User) -> Token:
        _ = user
        return _token()

    monkeypatch.setattr(enrollment_views, "redeem", redeem)
    monkeypatch.setattr(enrollment_views, "issue", issue)
    response = client.post("/api/v3/enrollment", json={"code": "CODE1234", "callsign": "bravo2"})
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == {
        "id": compact(uid("bravo2")),
        "name": "bravo2",
        "callsign": "bravo2",
        "approvalCode": approval_code(_user("bravo2")),
        "approved": False,
        # The client makes its signing request before approval
        "certificateCommonName": "local-dev#bravo2",
        "certificateUri": "urn:opendefence:user:bravo2",
    }
    assert body["token"]["accessToken"] == "token"
    assert body["token"]["tokenType"] == "Bearer"


@pytest.mark.parametrize(("error", "status"), [(InviteNotRedeemable, 404), (CallsignTaken, 409)])
def test_enroll_errors(monkeypatch: pytest.MonkeyPatch, error: type[Exception], status: int) -> None:
    """Bad codes are 404, taken callsigns 409."""

    async def redeem(code: str, callsign: str) -> User:
        raise error

    monkeypatch.setattr(enrollment_views, "redeem", redeem)
    response = client.post("/api/v3/enrollment", json={"code": "CODE1234", "callsign": "bravo2"})
    assert response.status_code == status


@pytest.mark.parametrize("callsign", ["Not Valid!", "_foxtrot", "ab"])
def test_enroll_rejects_bad_callsign(callsign: str) -> None:
    """Callsigns must match the User callsign pattern, which reserves the leading underscore."""
    response = client.post("/api/v3/enrollment", json={"code": "CODE1234", "callsign": callsign})
    assert response.status_code == 422


def test_enrollment_status_requires_token() -> None:
    """Status needs a bearer token."""
    assert client.get("/api/v3/enrollment").status_code == 401


def test_enrollment_status(as_user: None) -> None:
    """Status shows the calling user's enrollment."""
    _ = as_user
    response = client.get("/api/v3/enrollment")
    assert response.status_code == 200
    body = response.json()
    common_name, uri = certificate_identity(_user())
    assert (body["name"], body["approved"]) == ("alpha1", True)
    assert (body["certificateCommonName"], body["certificateUri"]) == (common_name, uri)
    assert common_name.startswith("local-dev#")


def _csr(user: User) -> str:
    """Valid CSR for the user's certificate identity, as a browser would build it."""
    common_name, uri = certificate_identity(user)
    request = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)]))
        .add_extension(x509.SubjectAlternativeName([x509.UniformResourceIdentifier(uri)]), critical=False)
        .sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
    )
    return request.public_bytes(serialization.Encoding.PEM).decode()


def _as(user: User) -> None:
    app.dependency_overrides[jwt_user] = lambda: user


def _send_csr(user: User, csr: str) -> int:
    """Send the CSR as this user and return the status code."""
    _as(user)
    return client.post("/api/v3/certificates/csr", json={"csr": csr}).status_code


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch, as_user: None) -> dict[str, CertificateRequest]:
    """The CertificateRequests of alpha1 by name."""
    _ = as_user
    store: dict[str, CertificateRequest] = {}

    async def async_list(namespace: str, label_selector: str) -> FakeList[CertificateRequest]:
        assert (namespace, label_selector) == ("opendefence-client-certs", "platform.opendefence.fi/user=alpha1")
        return FakeList(list(store.values()))

    async def async_create(self: CertificateRequest) -> CertificateRequest:
        assert self.metadata is not None
        self.metadata.uid = uid(self.name or "")
        store[self.name or ""] = self
        return self

    monkeypatch.setattr(CertificateRequest, "async_list", async_list)
    monkeypatch.setattr(CertificateRequest, "async_create", async_create)
    return store


def _issued(name: str) -> CertificateRequest:
    """A signed CertificateRequest."""
    status = CertificateRequestStatus(
        certificate=base64.b64encode(f"{name}\n".encode()).decode(), ca=base64.b64encode(b"ca\n").decode()
    )
    return CertificateRequest(metadata=ObjectMeta(name=name), status=status)


def _ready(user: User) -> User:
    """Two issued certificates, of which the newer one, alpha1-2, is accepted."""
    accept_certificate(user, make_client_certificate(*certificate_identity(user), serial=0xA2))
    user.status = UserStatus(
        certificates=[
            UserCertificate(name="alpha1-1", label="phone", state="Issued", serial="a1"),
            UserCertificate(name="alpha1-2", label="phone", state="Issued", serial="a2"),
        ]
    )
    return user


def test_csr_requires_token() -> None:
    """Sending a CSR needs a bearer token."""
    assert client.post("/api/v3/certificates/csr", json={"csr": "x"}).status_code == 401


@pytest.mark.parametrize(("problem", "status"), [("revoked", 403), ("identity", 400), ("garbage", 400)])
def test_csr_rejected(as_user: None, problem: str, status: int) -> None:
    """Revoked users and CSRs for another identity are refused."""
    _ = as_user
    user = _user(approved=True)
    csr = _csr(user)
    if problem == "revoked":
        user.spec.revoked_at = datetime.now(UTC)
    if problem == "identity":
        csr = _csr(_user("bravo2", approved=True))
    assert _send_csr(user, "not a csr" if problem == "garbage" else csr) == status


@pytest.mark.parametrize("approved", [True, False])
def test_csr_creates_one_request(requests: dict[str, CertificateRequest], approved: bool) -> None:
    """A CSR becomes a CertificateRequest, also before approval; the same CSR again makes no second one."""
    user = _user(approved=approved)
    csr = _csr(user)
    _as(user)
    first, again = (client.post("/api/v3/certificates/csr", json={"csr": csr}) for _ in range(2))
    assert (first.status_code, again.status_code) == (202, 202)
    [(name, created)] = requests.items()
    assert first.json() == again.json() and first.json()["approvalCode"] == approval_code(created)
    assert (name, created.status) == ("alpha1-0", None)
    assert created.spec is not None and base64.b64decode(created.spec.request).decode() == csr
    assert first.json()["name"] == name


def test_csr_takes_the_next_free_name(requests: dict[str, CertificateRequest]) -> None:
    """The index follows the requests and the listed certificates whose request is gone."""
    user = _ready(_user(approved=True))
    assert [_send_csr(user, _csr(user)), _send_csr(user, _csr(user))] == [202, 202]
    assert list(requests) == ["alpha1-3", "alpha1-4"]


@pytest.mark.usefixtures("requests")
def test_csr_race_is_a_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two CSRs at the same time want one name; the second client tries again."""
    taken = AsyncMock(side_effect=ResourceConflict("exists", status_code=409))
    monkeypatch.setattr(CertificateRequest, "async_create", taken)
    user = _user(approved=True)
    assert _send_csr(user, _csr(user)) == 409


@pytest.mark.parametrize("state", ["no-status", "revoked", "unsigned", "not-accepted"])
def test_pem_not_issued(requests: dict[str, CertificateRequest], state: str) -> None:
    """A certificate is served only once the controller accepted it."""
    user = _user(approved=True)
    if state != "no-status":
        _ready(user)
    if state == "revoked":
        user.spec.revoked_at = datetime.now(UTC)
    requests["alpha1-2"] = _issued("alpha1-2")
    if state == "unsigned":
        requests["alpha1-2"].status = None
    if state == "not-accepted":
        assert user.metadata is not None
        user.metadata.annotations = {}
    _as(user)
    assert client.get("/api/v3/certificates/alpha1-2/chain.pem").status_code == 409


def test_pem_download(requests: dict[str, CertificateRequest]) -> None:
    """The chain is served leaf first. A missing name, or one of another User, is a 404."""
    _as(_ready(_user(approved=True)))
    for name in ("alpha1-1", "alpha1-2", "bravo2-0"):
        requests[name] = _issued(name)
    response = client.get("/api/v3/certificates/alpha1-2/chain.pem")
    assert response.status_code == 200
    assert response.content == b"alpha1-2\nca\n"
    assert response.headers["content-type"] == "application/x-pem-file"
    for name in ("alpha1-3", "bravo2-0"):
        assert client.get(f"/api/v3/certificates/{name}/chain.pem").status_code == 404
