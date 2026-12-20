"""One-shot issuance from client CSRs, approval consumption, identity, publication, certificate records, and cleanup."""

import base64
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from cloudcoil.apimachinery import ObjectMeta, Time
from cloudcoil.controller import Context, Wait
from cloudcoil.errors import ResourceConflict
from cloudcoil.models.cert_manager.v1 import CertificateRequest, CertificateRequestStatus, Condition
from cloudcoil.models.kubernetes.core.v1 import Secret
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID
from pydantic import ValidationError

from lib_opendefence_core.models.v1alpha1 import ACCEPTED_CREDENTIALS_ANNOTATION, CERTIFICATE_READY_CONDITION, User
from opendefence_core.certificates import (
    APPROVAL_ANNOTATION,
    accepted_entry,
    certificate_identity,
    check_csr,
    wants_certificate,
)
from opendefence_core.config import Config
from opendefence_core.k8s_controller import config as controller_config
from opendefence_core.k8s_controller.controllers._certificates import (
    EMPTY_CREDENTIALS,
    accepted_credential,
    new_request,
    public_key_fingerprint,
    reconcile_certificate,
)
from opendefence_core.k8s_controller.controllers.users import reconcile_user
from opendefence_core.naming import CLIENT_CERT_NAMESPACE, CLIENT_ISSUER, USER_LABEL, user_certificate_name
from tests.factories import make_user
from tests.fakes import FakeClient, FakeContext

CN = "local-dev#alpha1"
URI = "urn:opendefence:user:alpha1"


def _csr(
    key: ec.EllipticCurvePrivateKey | rsa.RSAPrivateKey | None = None,
    common_name: str = CN,
    sans: list[x509.GeneralName] | None = None,
    extra: x509.ExtensionType | None = None,
) -> bytes:
    """PEM CSR as a browser would build it, with overridable parts."""
    builder = x509.CertificateSigningRequestBuilder().subject_name(
        x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    )
    builder = builder.add_extension(
        x509.SubjectAlternativeName(sans if sans is not None else [x509.UniformResourceIdentifier(URI)]),
        critical=False,
    )
    if extra is not None:
        builder = builder.add_extension(extra, critical=False)
    signed = builder.sign(key or ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
    return signed.public_bytes(serialization.Encoding.PEM)


def _request_for(user: User) -> str:
    """A valid client CSR for the user's current identity, with a fresh key."""
    common_name, uri = certificate_identity(user)
    return _csr(common_name=common_name, sans=[x509.UniformResourceIdentifier(uri)]).decode()


def _approved() -> User:
    """Approved user that has already sent a valid CSR."""
    user = make_user(approved_at=datetime.now(UTC))
    user.spec.certificate_signing_request = _request_for(user)
    return user


def _context(user: User) -> FakeContext:
    return FakeContext(clients={User: FakeClient([user])}, parent=user)


async def _current(ctx: FakeContext) -> User:
    assert ctx.parent is not None
    return await ctx.get(User, ctx.parent.name or "")


async def _reconcile(ctx: FakeContext) -> None:
    await reconcile_certificate(await _current(ctx), cast(Context[User], ctx))


async def _send(ctx: FakeContext, csr: str | None = None) -> None:
    """Store a CSR on the User, as the API does."""
    user = await _current(ctx)
    user.spec.certificate_signing_request = csr or _request_for(user)


def _names(ctx: FakeContext, resource: type[CertificateRequest | Secret]) -> list[str]:
    """Names of the stored resources of this kind, by index."""
    names = [obj.name or "" for obj in ctx.clients[resource]._objects.values()]
    return sorted(names, key=lambda name: int(name.rsplit("-", 1)[1]))


def _created(ctx: FakeContext) -> list[CertificateRequest]:
    """The CertificateRequests that the controller created, in order."""
    return ctx.clients.setdefault(CertificateRequest, FakeClient()).created


async def _request(ctx: FakeContext) -> CertificateRequest:
    """The newest CertificateRequest of the user."""
    return await ctx.get(CertificateRequest, _names(ctx, CertificateRequest)[-1], namespace=CLIENT_CERT_NAMESPACE)


def _secret(name: str, certificate: x509.Certificate, user: str = "alpha1") -> Secret:
    """A certificate Secret as the controller writes it."""
    return Secret(
        metadata=ObjectMeta(name=name, namespace=CLIENT_CERT_NAMESPACE, labels={USER_LABEL: user}),
        type="Opaque",
        immutable=True,
        data={"tls.crt": base64.b64encode(certificate.public_bytes(serialization.Encoding.PEM)).decode()},
    )


async def _issued(ctx: FakeContext, *, expired: bool = False) -> CertificateRequest:
    """Simulate the CA signing the exact CSR and returning its issuer certificate."""
    request = await _request(ctx)
    assert request.spec is not None
    csr = x509.load_pem_x509_csr(base64.b64decode(request.spec.request))
    ca_key = ec.generate_private_key(ec.SECP256R1())
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-ca")])
    now = datetime.now(UTC)
    ca = (
        x509.CertificateBuilder()
        .subject_name(issuer)
        .issuer_name(issuer)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=365))
        .sign(ca_key, hashes.SHA256())
    )
    leaf = (
        x509.CertificateBuilder()
        .subject_name(csr.subject)
        .issuer_name(issuer)
        .public_key(csr.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=2))
        .not_valid_after(now + timedelta(days=-1 if expired else 120))
        .add_extension(csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value, critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    approved = request.status.conditions if request.status else None
    request.status = CertificateRequestStatus(
        certificate=base64.b64encode(leaf.public_bytes(serialization.Encoding.PEM)).decode(),
        ca=base64.b64encode(ca.public_bytes(serialization.Encoding.PEM)).decode(),
        conditions=[*(approved or []), Condition(type="Ready", status="True")],
    )
    return request


async def _issue(ctx: FakeContext) -> CertificateRequest:
    """Consume the approval, sign the CSR, and publish the credential."""
    await _reconcile(ctx)
    request = await _issued(ctx)
    await _reconcile(ctx)
    return request


def _instance(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """Use another instance name in the certificate CN for this test."""
    config = Config(domain=f"{name}.opendefence.fi", instance=name)
    monkeypatch.setattr("opendefence_core.certificates.get_core_config", lambda: config)


def _duration(monkeypatch: pytest.MonkeyPatch, duration: str) -> None:
    """Use another certificate duration for this test."""
    config = controller_config.Config(user_certificate_duration=duration)
    monkeypatch.setattr(
        "opendefence_core.k8s_controller.controllers._certificates.get_controller_config", lambda: config
    )


def _annotations(user: User) -> dict[str, str]:
    assert user.metadata is not None
    return user.metadata.annotations or {}


def test_identity_and_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the User name enters the SAN and the CN; the request carries the client CSR unchanged."""
    user = make_user(approved_at=datetime.now(UTC))
    csr = _request_for(user)
    request = new_request(user, csr, 3)
    assert request.name == user_certificate_name(user, 3) == "alpha1-3"
    assert request.metadata is not None and request.metadata.labels == {USER_LABEL: "alpha1"}
    assert request.spec is not None
    assert base64.b64decode(request.spec.request).decode() == csr
    assert request.spec.duration == "2880h"
    assert request.spec.issuer_ref.name == CLIENT_ISSUER
    assert request.spec.usages == ["digital signature", "client auth"]
    common_name, uri = certificate_identity(user)
    assert (common_name, uri) == (CN, URI)
    user.spec.callsign = "renamed"
    assert user.metadata is not None
    user.metadata.uid = "00000000-0000-0000-0000-000000000001"  # A restore gives a new UID
    assert certificate_identity(user) == (common_name, uri)
    _instance(monkeypatch, "another-instance")
    _duration(monkeypatch, "1440h")
    changed = new_request(user, csr, 1)
    assert changed.spec is not None and changed.spec.duration == "1440h"
    assert certificate_identity(user)[0] == "another-instance#alpha1"


@pytest.mark.parametrize("duration", ["0h", "-1h", "4months", "", "1s"])
def test_invalid_duration(duration: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORE_CONTROLLER_USER_CERTIFICATE_DURATION", duration)
    with pytest.raises(ValidationError, match="user_certificate_duration"):
        controller_config.Config()


def test_instance_name_fits_the_common_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """The longest accepted instance name and a generated User name give a CN of at most 64 characters."""
    with pytest.raises(ValidationError, match="at most 53"):
        Config(domain="example.org", instance="x" * 54)
    _instance(monkeypatch, "x" * 53)
    assert len(certificate_identity(make_user("user-abcde"))[0]) == 64


def test_wants_certificate() -> None:
    now = datetime.now(UTC)
    assert wants_certificate(make_user(approved_at=now))
    assert not wants_certificate(make_user())
    assert not wants_certificate(make_user(approved_at=now, revoked_at=now))
    assert not wants_certificate(make_user(certificate_approved_at=now))


def test_check_csr_accepts_exact_identity() -> None:
    csr = check_csr(_csr(), CN, URI)
    assert isinstance(csr.public_key(), ec.EllipticCurvePublicKey)


def _bad_signature() -> bytes:
    der = bytearray(x509.load_pem_x509_csr(_csr()).public_bytes(serialization.Encoding.DER))
    der[-1] ^= 1
    return x509.load_der_x509_csr(bytes(der)).public_bytes(serialization.Encoding.PEM)


def _unknown_oid(oid: str) -> Callable[[], bytes]:
    """A P-256 CSR whose key algorithm or curve OID is changed to one the library does not know."""

    def build() -> bytes:
        known = bytes.fromhex(oid)
        der = x509.load_pem_x509_csr(_csr()).public_bytes(serialization.Encoding.DER)
        return x509.load_der_x509_csr(der.replace(known, known[:-1] + b"\x7f", 1)).public_bytes(
            serialization.Encoding.PEM
        )

    return build


@pytest.mark.parametrize(
    ("pem", "message"),
    [
        (b"not a csr", "not a valid PEM"),
        (lambda: _csr(key=rsa.generate_private_key(public_exponent=65537, key_size=2048)), "P-256"),
        (lambda: _csr(key=ec.generate_private_key(ec.SECP384R1())), "P-256"),
        (_unknown_oid("06072a8648ce3d0201"), "P-256"),  # id-ecPublicKey  # pragma: allowlist secret
        (_unknown_oid("06082a8648ce3d030107"), "P-256"),  # secp256r1  # pragma: allowlist secret
        (_bad_signature, "signature"),
        (lambda: _csr(common_name="alpha"), "subject"),
        (lambda: _csr(sans=[x509.UniformResourceIdentifier("urn:opendefence:user:bravo2")]), "subjectAltName"),
        (
            lambda: _csr(sans=[x509.UniformResourceIdentifier(URI), x509.DNSName("example.org")]),
            "subjectAltName",
        ),
        (lambda: _csr(extra=x509.BasicConstraints(ca=True, path_length=None)), "subjectAltName"),
    ],
    ids=[
        "garbage",
        "rsa",
        "p384",
        "unknown-key",
        "unknown-curve",
        "bad-signature",
        "wrong-cn",
        "wrong-uri",
        "extra-san",
        "extra-extension",
    ],
)
def test_check_csr_rejects(pem: bytes | Callable[[], bytes], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_csr(pem if isinstance(pem, bytes) else pem(), CN, URI)


async def test_one_shot_issuance_and_publication(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sign the client CSR once, keep no private key, and never rotate on rename or config change."""
    user = _approved()
    assert user.metadata is not None
    user.metadata.annotations = {"example.org/keep": "yes"}
    ctx = _context(user)
    await _reconcile(ctx)
    assert ctx.conditions[-1] == (CERTIFICATE_READY_CONDITION, False, "Issuing", "")
    current = await _current(ctx)
    assert current.spec.certificate_signing_request is None
    assert APPROVAL_ANNOTATION in _annotations(current)
    assert [type(item) for item in _created(ctx)] == [CertificateRequest]
    # cert-manager signs only an approved request, and only core approves for its issuer
    pending = await _request(ctx)
    assert pending.status is not None and pending.status.conditions is not None
    assert [(c.type, c.status) for c in pending.status.conditions] == [("Approved", "True")]
    request = await _issued(ctx)
    await _reconcile(ctx)
    signed = (await _request(ctx)).status
    assert signed is not None and [c.type for c in signed.conditions or []] == ["Approved", "Ready"]  # Approved once
    current = await _current(ctx)
    annotations = _annotations(current)
    assert annotations["example.org/keep"] == "yes"
    record = json.loads(annotations[ACCEPTED_CREDENTIALS_ANNOTATION])
    assert record["version"] == 1 and len(record["accepted"]) == 1
    assert request.status is not None and request.status.certificate is not None
    leaf = x509.load_pem_x509_certificates(base64.b64decode(request.status.certificate))[0]
    credential = record["accepted"][0]
    assert credential["fingerprintSha256"] == leaf.fingerprint(hashes.SHA256()).hex()
    assert credential["serial"] == format(leaf.serial_number, "x")
    assert credential["issuerId"].startswith("sha256:")
    assert ctx.status["public_key"] == public_key_fingerprint(request.status.certificate)
    assert ctx.status["public_key"] != credential["fingerprintSha256"]
    assert ctx.conditions[-1] == (CERTIFICATE_READY_CONDITION, True, "Issued", "")
    [secret] = ctx.clients[Secret]._objects.values()
    assert (secret.name, secret.namespace, secret.type, secret.immutable) == (
        "alpha1-0",
        CLIENT_CERT_NAMESPACE,
        "Opaque",
        True,
    )
    assert secret.metadata is not None and secret.metadata.labels == {USER_LABEL: "alpha1"}
    assert not secret.metadata.owner_references  # A restore must not garbage-collect it
    assert secret.data is not None and list(secret.data) == ["tls.crt"]
    assert base64.b64decode(secret.data["tls.crt"]) == leaf.public_bytes(serialization.Encoding.PEM)
    [listed] = ctx.status["certificates"]
    assert (listed.name, listed.serial) == ("alpha1-0", credential["serial"])
    assert (listed.not_before, listed.not_after) == (leaf.not_valid_before_utc, leaf.not_valid_after_utc)
    current.spec.callsign = "renamed"
    _instance(monkeypatch, "another-instance")
    _duration(monkeypatch, "24h")
    patches = len(ctx.clients[User].patches)
    _created(ctx).clear()
    await _reconcile(ctx)
    assert len(ctx.clients[User].patches) == patches
    assert _created(ctx) == []
    assert ctx.conditions[-1][2] == "Issued"


async def test_approval_waits_for_a_request() -> None:
    """Approval alone creates nothing and is not consumed until the client sends a CSR."""
    ctx = _context(make_user(approved_at=datetime.now(UTC)))
    await _reconcile(ctx)
    assert _created(ctx) == []
    assert ctx.conditions[-1][2] == "AwaitingRequest"
    assert APPROVAL_ANNOTATION not in _annotations(await _current(ctx))
    await _send(ctx)
    await _reconcile(ctx)
    assert [type(item) for item in _created(ctx)] == [CertificateRequest]


@pytest.mark.parametrize("problem", ["wrong-cn", "wrong-uri", "rsa", "garbage"])
async def test_invalid_request_keeps_the_approval(problem: str) -> None:
    ctx = _context(make_user(approved_at=datetime.now(UTC)))
    user = await _current(ctx)
    common_name, uri = certificate_identity(user)
    bad = {
        "wrong-cn": lambda: _csr(common_name="local-dev#ffffffff", sans=[x509.UniformResourceIdentifier(uri)]),
        "wrong-uri": lambda: _csr(
            common_name=common_name, sans=[x509.UniformResourceIdentifier("urn:opendefence:user:bravo2")]
        ),
        "rsa": lambda: _csr(
            key=rsa.generate_private_key(public_exponent=65537, key_size=2048),
            common_name=common_name,
            sans=[x509.UniformResourceIdentifier(uri)],
        ),
        "garbage": lambda: b"not a csr",
    }[problem]().decode()
    await _send(ctx, bad)
    await _reconcile(ctx)
    assert _created(ctx) == []
    name, status, reason, message = ctx.conditions[-1]
    assert (name, status, reason) == (CERTIFICATE_READY_CONDITION, False, "InvalidRequest")
    assert message
    current = await _current(ctx)
    assert APPROVAL_ANNOTATION not in _annotations(current)
    assert current.spec.certificate_signing_request == bad
    await _send(ctx)
    await _reconcile(ctx)
    assert [type(item) for item in _created(ctx)] == [CertificateRequest]


async def test_request_after_consumption_is_never_signed() -> None:
    """A CSR sent after its approval was used is cleared, and a later renewal approval waits for a new one."""
    ctx = _context(_approved())
    await _issue(ctx)
    await _send(ctx)
    _created(ctx).clear()
    await _reconcile(ctx)
    current = await _current(ctx)
    assert current.spec.certificate_signing_request is None
    assert _created(ctx) == []
    assert ctx.conditions[-1][2] == "Issued"
    assert current.spec.approved_at is not None
    current.spec.certificate_approved_at = current.spec.approved_at + timedelta(seconds=1)
    await _reconcile(ctx)
    assert _created(ctx) == []
    assert ctx.conditions[-1][2] == "AwaitingRequest"


async def test_request_of_a_pending_user_waits_for_approval() -> None:
    """A CSR sent before approval makes a request that nothing approves; the approval of the User approves it."""
    user = make_user()
    ctx = _context(user)
    await _reconcile(ctx)
    assert ctx.conditions[-1][2] == "AwaitingRequest"
    await _send(ctx)
    await _reconcile(ctx)
    assert (await _current(ctx)).spec.certificate_signing_request is None
    assert ctx.conditions[-1][2] == "PendingApproval"
    waiting = await _request(ctx)
    assert (waiting.name, waiting.status) == ("alpha1-0", None)
    assert not (waiting.metadata and waiting.metadata.owner_references)  # A restore changes the UID (ADR 0003)
    # A pending User has at most one request: a second CSR is dropped
    await _send(ctx)
    await _reconcile(ctx)
    assert _names(ctx, CertificateRequest) == ["alpha1-0"]
    (await _current(ctx)).spec.approved_at = datetime.now(UTC)
    await _reconcile(ctx)
    approved = (await _request(ctx)).status
    assert approved is not None and [c.type for c in approved.conditions or []] == ["Approved"]
    assert ctx.conditions[-1][2] == "Issuing"
    await _issued(ctx)
    await _reconcile(ctx)
    assert ctx.conditions[-1][2] == "Issued"


async def test_request_of_a_deleted_user_with_the_same_name_is_never_taken() -> None:
    """A denied User leaves its request; the approval of a new User with that name does not sign it."""
    user = make_user(approved_at=datetime.now(UTC))
    assert user.metadata is not None
    user.metadata.creation_timestamp = Time(datetime.now(UTC))
    ctx = _context(user)
    left = new_request(user, _request_for(user), 0)
    assert left.metadata is not None
    left.metadata.creation_timestamp = Time(datetime.now(UTC) - timedelta(days=1))
    await (await ctx.client(CertificateRequest)).create(left)
    await _reconcile(ctx)
    assert ctx.conditions[-1][2] == "AwaitingRequest"
    assert (await _request(ctx)).status is None
    await _send(ctx)
    await _reconcile(ctx)
    assert _names(ctx, CertificateRequest) == ["alpha1-0", "alpha1-1"]  # The index of the old request stays taken
    assert ctx.conditions[-1][2] == "Issuing"


async def test_revocation_deletes_the_request_that_waits() -> None:
    ctx = _context(make_user())
    await _send(ctx)
    await _reconcile(ctx)
    (await _current(ctx)).spec.revoked_at = datetime.now(UTC)
    await _reconcile(ctx)
    assert _names(ctx, CertificateRequest) == []
    assert ctx.conditions[-1][2] == "Revoked"


async def test_missing_request_requires_fresh_approval() -> None:
    ctx = _context(_approved())
    await _issue(ctx)
    user = await _current(ctx)
    await ctx.clients[CertificateRequest].delete(user_certificate_name(user, 0), namespace=CLIENT_CERT_NAMESPACE)
    _created(ctx).clear()
    await _reconcile(ctx)
    assert _created(ctx) == []
    assert ctx.status["public_key"] is None
    assert ctx.conditions[-1][2] == "FreshApprovalRequired"
    current = await _current(ctx)
    assert _annotations(current)[ACCEPTED_CREDENTIALS_ANNOTATION] == EMPTY_CREDENTIALS
    assert current.spec.approved_at is not None
    current.spec.certificate_approved_at = current.spec.approved_at + timedelta(seconds=1)
    await _send(ctx)
    await _reconcile(ctx)
    assert [item.name for item in _created(ctx)] == ["alpha1-1"]  # The Secret alpha1-0 keeps the index taken
    assert (await _current(ctx)).spec.approved_at == user.spec.approved_at


async def test_expiry_does_not_renew() -> None:
    ctx = _context(_approved())
    await _reconcile(ctx)
    await _issued(ctx, expired=True)
    _created(ctx).clear()
    await _reconcile(ctx)
    assert _created(ctx) == []
    assert ctx.status["public_key"] is None
    assert ctx.conditions[-1][2] == "CertificateOutsideValidity"


async def test_same_key_different_certificates_have_distinct_accepted_fingerprints() -> None:
    ctx = _context(_approved())
    await _reconcile(ctx)
    user = await _current(ctx)
    first = accepted_credential(user, await _issued(ctx))
    second = accepted_credential(user, await _issued(ctx))
    assert first["fingerprintSha256"] != second["fingerprintSha256"]
    assert first["issuerId"] != second["issuerId"]


@pytest.mark.parametrize("tamper", ["identity", "key", "ca", "label"])
async def test_invalid_issuance_is_not_accepted(tamper: str) -> None:
    ctx = _context(_approved())
    await _reconcile(ctx)
    request = await _issued(ctx)
    user = await _current(ctx)
    if tamper == "identity":
        renamed = user.model_copy(deep=True)
        assert renamed.metadata is not None
        renamed.metadata.name = "bravo2"
        with pytest.raises(ValueError, match="unrelated"):
            accepted_credential(renamed, request)
        return
    if tamper == "label":
        assert request.metadata is not None
        request.metadata.labels = {USER_LABEL: "bravo2"}
        with pytest.raises(ValueError, match="unrelated"):
            accepted_credential(user, request)
        return
    if tamper == "key":
        assert request.spec is not None
        request.spec.request = base64.b64encode(_request_for(user).encode()).decode()
    else:
        assert request.status is not None
        request.status.ca = None
    with pytest.raises(ValueError):
        await _reconcile(ctx)
    assert not json.loads(_annotations(user).get(ACCEPTED_CREDENTIALS_ANNOTATION, EMPTY_CREDENTIALS))["accepted"]


async def test_cleanup_precedes_missing_references() -> None:
    user = _approved()
    ctx = _context(user)
    await _issue(ctx)
    current = await _current(ctx)
    current.spec.assigned_roles = make_user(roles=["missing"]).spec.assigned_roles
    current.spec.revoked_at = datetime.now(UTC)
    with pytest.raises(Wait):
        await reconcile_user(current, cast(Context[User], ctx))
    assert ctx.clients[CertificateRequest].deleted[-1] == (CLIENT_CERT_NAMESPACE, "alpha1-0")
    assert _names(ctx, Secret) == ["alpha1-0"]  # The record of the withdrawn certificate stays
    assert ctx.status["public_key"] is None
    current = await _current(ctx)
    assert _annotations(current)[ACCEPTED_CREDENTIALS_ANNOTATION] == EMPTY_CREDENTIALS
    assert APPROVAL_ANNOTATION in _annotations(current)


async def test_issuance_precedes_missing_references() -> None:
    """A role that no longer exists, as after an Integration is removed, does not block a certificate."""
    user = _approved()
    user.spec.assigned_roles = make_user(roles=["missing"]).spec.assigned_roles
    ctx = _context(user)
    with pytest.raises(Wait):
        await reconcile_user(await _current(ctx), cast(Context[User], ctx))
    assert await _request(ctx)


async def test_reusing_consumed_approval_does_not_issue_again() -> None:
    ctx = _context(_approved())
    await _reconcile(ctx)
    user = await _current(ctx)
    user.spec.revoked_at = datetime.now(UTC)
    await _reconcile(ctx)
    user = await _current(ctx)
    user.spec.revoked_at = None
    await _send(ctx)
    _created(ctx).clear()
    await _reconcile(ctx)
    assert _created(ctx) == []
    assert ctx.conditions[-1][2] == "FreshApprovalRequired"


async def test_stale_approval_cannot_approve_a_request() -> None:
    """A reconcile that still sees the User as approved makes a request, but cannot approve it."""
    user = _approved()
    ctx = _context(user)
    stale = user.model_copy(deep=True)
    assert user.metadata is not None
    user.metadata.resource_version = "2"
    user.spec.revoked_at = datetime.now(UTC)
    with pytest.raises(ResourceConflict):
        await reconcile_certificate(stale, cast(Context[User], ctx))
    assert (await _request(ctx)).status is None
    await _reconcile(ctx)
    assert _names(ctx, CertificateRequest) == []  # The revoked User keeps no request that waits


async def test_old_material_cannot_be_accepted_under_a_new_approval() -> None:
    """A failed renewal cannot publish the previous request as the newly approved credential."""
    ctx = _context(_approved())
    await _reconcile(ctx)
    request = await _issued(ctx)
    user = await _current(ctx)
    assert user.spec.approved_at is not None and user.metadata is not None
    user.spec.certificate_approved_at = user.spec.approved_at + timedelta(seconds=1)
    user.metadata.annotations = {APPROVAL_ANNOTATION: user.spec.certificate_approved_at.isoformat()}
    with pytest.raises(ValueError, match="another approval"):
        accepted_credential(user, request)
    await _reconcile(ctx)
    assert ctx.status["public_key"] is None
    assert ctx.conditions[-1][2] == "FreshApprovalRequired"


async def test_partial_approval_does_not_retry_issuance(monkeypatch: pytest.MonkeyPatch) -> None:
    """The approval stays consumed if the controller fails after it reserved the approval."""
    ctx = _context(_approved())

    async def fail_request(*_: object) -> CertificateRequest:
        raise RuntimeError("approval interrupted")

    client = await ctx.client(CertificateRequest)
    original = client.patch
    monkeypatch.setattr(client, "patch", fail_request)
    with pytest.raises(RuntimeError, match="interrupted"):
        await _reconcile(ctx)
    monkeypatch.setattr(client, "patch", original)
    assert (await _current(ctx)).spec.certificate_signing_request is None
    await _reconcile(ctx)
    assert (await _request(ctx)).status is None  # The request still waits; only a fresh approval takes it
    assert ctx.conditions[-1][2] == "FreshApprovalRequired"


async def test_failed_creation_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing is reserved before the request exists, so the next reconcile makes it."""
    ctx = _context(_approved())

    async def fail_request(_: CertificateRequest) -> CertificateRequest:
        raise RuntimeError("creation interrupted")

    client = await ctx.client(CertificateRequest)
    original = client.create
    monkeypatch.setattr(client, "create", fail_request)
    with pytest.raises(RuntimeError, match="interrupted"):
        await _reconcile(ctx)
    monkeypatch.setattr(client, "create", original)
    await _reconcile(ctx)
    assert _names(ctx, CertificateRequest) == ["alpha1-0"]
    assert ctx.conditions[-1][2] == "Issuing"


@pytest.mark.parametrize("explicit_initial", [False, True])
async def test_renewal_preserves_original_approval(explicit_initial: bool) -> None:
    """A fresh certificate approval and a new CSR give one new certificate and keep enrollment history."""
    original = datetime.now(UTC)
    first_approval = original + timedelta(seconds=1) if explicit_initial else original
    user = make_user(approved_at=original, certificate_approved_at=first_approval if explicit_initial else None)
    user.spec.certificate_signing_request = _request_for(user)
    ctx = _context(user)
    old = await _issue(ctx)
    current = await _current(ctx)
    current.spec.certificate_approved_at = first_approval + timedelta(seconds=1)
    await _send(ctx)
    new = await _issue(ctx)
    current = await _current(ctx)
    assert current.spec.approved_at == original and current.spec.certificate_approved_at is not None
    assert _annotations(current)[APPROVAL_ANNOTATION] == current.spec.certificate_approved_at.isoformat()
    assert old.spec is not None and new.spec is not None and old.status is not None and new.status is not None
    assert new.spec.request != old.spec.request
    assert new.status.certificate != old.status.certificate
    assert (old.name, new.name) == ("alpha1-0", "alpha1-1")
    assert _names(ctx, CertificateRequest) == _names(ctx, Secret) == ["alpha1-0", "alpha1-1"]
    assert [entry.name for entry in ctx.status["certificates"]] == ["alpha1-0", "alpha1-1"]
    record = json.loads(_annotations(current)[ACCEPTED_CREDENTIALS_ANNOTATION])
    assert [entry["serial"] for entry in record["accepted"]] == [ctx.status["certificates"][1].serial]
    _created(ctx).clear()
    await _reconcile(ctx)
    assert _created(ctx) == []


@pytest.mark.parametrize("change", ["enrollment", "clear", "older", "same"])
async def test_only_fresh_certificate_approval_can_renew(change: str) -> None:
    """Enrollment edits and old certificate approvals preserve the current certificate."""
    original = datetime.now(UTC)
    approved = original + timedelta(seconds=1)
    user = make_user(approved_at=original, certificate_approved_at=approved)
    user.spec.certificate_signing_request = _request_for(user)
    ctx = _context(user)
    await _issue(ctx)
    current = await _current(ctx)
    if change == "enrollment":
        current.spec.approved_at = approved + timedelta(seconds=1)
    elif change == "clear":
        current.spec.certificate_approved_at = None
    elif change == "older":
        current.spec.certificate_approved_at = original
    await _send(ctx)
    _created(ctx).clear()
    fingerprint = ctx.status["public_key"]
    await _reconcile(ctx)
    assert _created(ctx) == []
    assert ctx.status["public_key"] == fingerprint
    assert ctx.conditions[-1][2] == "Issued"
    await ctx.clients[CertificateRequest].delete(user_certificate_name(current, 0), namespace=CLIENT_CERT_NAMESPACE)
    _created(ctx).clear()
    await _reconcile(ctx)
    assert _created(ctx) == []
    assert ctx.conditions[-1][2] == "FreshApprovalRequired"


NOW = datetime(2026, 11, 5, 12, tzinfo=UTC)


@pytest.mark.parametrize(
    ("case", "accepted"),
    [
        ("accepted", True),
        ("revoked", False),
        ("other-serial", False),
        ("empty", False),
        ("no-annotation", False),
        ("not-yet-valid", False),
        ("at-not-after", False),
    ],
)
def test_accepted_entry(case: str, accepted: bool) -> None:
    """Only the published serial of an unrevoked user is accepted, inside notBefore <= now < notAfter."""
    user = make_user(revoked_at=NOW if case == "revoked" else None)
    assert user.metadata is not None
    entry = {
        "fingerprintSha256": "ab" * 32,
        "serial": "1234",
        "issuerId": "sha256:" + "cd" * 32,
        "notBefore": (NOW + timedelta(seconds=1) if case == "not-yet-valid" else NOW - timedelta(days=1)).isoformat(),
        "notAfter": (NOW if case == "at-not-after" else NOW + timedelta(days=1)).isoformat(),
    }
    if case != "no-annotation":
        accepted_list: list[dict[str, str]] = [] if case == "empty" else [entry]
        user.metadata.annotations = {
            ACCEPTED_CREDENTIALS_ANNOTATION: json.dumps({"version": 1, "accepted": accepted_list})
        }
    serial = 0x1235 if case == "other-serial" else 0x1234
    assert accepted_entry(user, serial, NOW) == (entry if accepted else None)


def _leaf(serial: int, days: int = 120) -> x509.Certificate:
    """A self-signed user certificate with this serial."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, CN)])
    now = datetime.now(UTC).replace(microsecond=0)
    return (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(serial)
        .not_valid_before(now)
        .not_valid_after(now + timedelta(days=days))
        .sign(key, hashes.SHA256())
    )


async def test_restore_rebuilds_the_certificate_list_from_the_secrets() -> None:
    """A restore drops the status and the CertificateRequests; the Secrets give the list and the next index."""
    first, third = _leaf(0xA1), _leaf(0xA3)
    other = _secret("bravo2-7", _leaf(0xB7), user="bravo2")
    user = _approved()
    ctx = FakeContext(
        clients={
            User: FakeClient([user]),
            Secret: FakeClient([_secret("alpha1-3", third), _secret("alpha1-1", first), other]),
        },
        parent=user,
    )
    await _reconcile(ctx)
    assert [(entry.name, entry.serial) for entry in ctx.status["certificates"]] == [
        ("alpha1-1", "a1"),
        ("alpha1-3", "a3"),
    ]
    assert ctx.status["certificates"][1].not_after == third.not_valid_after_utc
    assert [item.name for item in _created(ctx)] == ["alpha1-4"]


async def test_certificate_list_skips_a_secret_that_is_not_a_certificate() -> None:
    """A Secret with the label but no readable certificate does not stop the reconcile."""
    broken = _secret("alpha1-1", _leaf(0xA1))
    broken.data = {"tls.crt": base64.b64encode(b"not a certificate").decode()}
    ctx = FakeContext(
        clients={User: FakeClient([make_user()]), Secret: FakeClient([broken, _secret("alpha1-2", _leaf(0xA2))])},
        parent=make_user(),
    )
    await _reconcile(ctx)
    assert [entry.name for entry in ctx.status["certificates"]] == ["alpha1-2"]


async def test_a_planted_secret_with_another_certificate_is_refused() -> None:
    """A Secret with the name of the new certificate but another certificate withdraws the credential."""
    ctx = _context(_approved())
    await _issue(ctx)
    ctx.clients[Secret] = FakeClient([_secret("alpha1-0", _leaf(0xBAD))])
    with pytest.raises(ValueError, match="alpha1-0"):
        await _reconcile(ctx)
    assert ctx.conditions[-1][2] == "InvalidCertificate"
    record = json.loads(_annotations(await _current(ctx))[ACCEPTED_CREDENTIALS_ANNOTATION])
    assert record["accepted"] == []


async def test_an_existing_secret_with_the_same_certificate_is_kept() -> None:
    """A Secret from an earlier, interrupted publication of the same certificate is accepted."""
    ctx = _context(_approved())
    await _issue(ctx)
    _created(ctx).clear()
    await _reconcile(ctx)  # Writes the same Secret again
    assert ctx.conditions[-1][2] == "Issued"
