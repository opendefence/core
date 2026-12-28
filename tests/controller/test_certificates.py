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

from lib_opendefence_core.models.v1alpha1 import (
    ACCEPTED_CREDENTIALS_ANNOTATION,
    CERTIFICATE_READY_CONDITION,
    User,
    UserCertificate,
)
from opendefence_core.api import config as api_config
from opendefence_core.api.lib.certificate_requests import new_request
from opendefence_core.certificates import (
    accepted_entry,
    certificate_identity,
    certificate_label,
    check_csr,
    wants_certificate,
)
from opendefence_core.config import Config
from opendefence_core.k8s_controller.controllers._certificates import (
    accepted_credential,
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
    unit: str | None = None,
) -> bytes:
    """PEM CSR as a browser would build it, with overridable parts."""
    names = [x509.NameAttribute(NameOID.COMMON_NAME, common_name)]
    if unit:
        names.append(x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, unit))
    builder = x509.CertificateSigningRequestBuilder().subject_name(x509.Name(names))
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
    return make_user(approved_at=datetime.now(UTC))


def _context(user: User) -> FakeContext:
    return FakeContext(clients={User: FakeClient([user])}, parent=user)


async def _sent(user: User) -> FakeContext:
    """Context of a user that has sent a valid CSR."""
    ctx = _context(user)
    await _send(ctx)
    return ctx


async def _current(ctx: FakeContext) -> User:
    assert ctx.parent is not None
    return await ctx.get(User, ctx.parent.name or "")


async def _reconcile(ctx: FakeContext) -> str:
    """Reconcile once and return the reason of CertificateReady."""
    await reconcile_certificate(await _current(ctx), cast(Context[User], ctx))
    return ctx.conditions[-1][2]


async def _send(ctx: FakeContext) -> None:
    """Create the next CertificateRequest, as the API does."""
    user = await _current(ctx)
    taken = [*_names(ctx, CertificateRequest), *_names(ctx, Secret)]
    index = max((int(name.rsplit("-", 1)[1]) for name in taken), default=-1) + 1
    await (await ctx.client(CertificateRequest)).create(new_request(user, _request_for(user), index))


def _names(ctx: FakeContext, resource: type[CertificateRequest | Secret]) -> list[str]:
    """Names of the stored resources of this kind, by index."""
    names = [obj.name or "" for obj in ctx.clients.setdefault(resource, FakeClient())._objects.values()]
    return sorted(names, key=lambda name: int(name.rsplit("-", 1)[1]))


async def _request(ctx: FakeContext) -> CertificateRequest:
    """The newest CertificateRequest of the user."""
    return await ctx.get(CertificateRequest, _names(ctx, CertificateRequest)[-1], namespace=CLIENT_CERT_NAMESPACE)


async def _request_conditions(ctx: FakeContext) -> list[str]:
    """Condition types of the newest CertificateRequest."""
    status = (await _request(ctx)).status
    return [condition.type for condition in (status.conditions if status else None) or []]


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


def _annotations(user: User) -> dict[str, str]:
    assert user.metadata is not None
    return user.metadata.annotations or {}


async def _accepted(ctx: FakeContext) -> list[str]:
    """Names of the listed certificates that are accepted now."""
    record = json.loads(_annotations(await _current(ctx)).get(ACCEPTED_CREDENTIALS_ANNOTATION, '{"accepted":[]}'))
    serials = [entry["serial"] for entry in record["accepted"]]
    return [entry.name for entry in ctx.status["certificates"] if entry.serial in serials]


def _states(ctx: FakeContext) -> dict[str, str]:
    """State of each listed certificate."""
    return {entry.name: entry.state for entry in ctx.status["certificates"]}


async def _approve(ctx: FakeContext) -> None:
    """An admin approves the newest request."""
    request = await _request(ctx)
    request.status = CertificateRequestStatus(conditions=[Condition(type="Approved", status="True")])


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
    monkeypatch.setenv("CORE_API_USER_CERTIFICATE_DURATION", "1440h")
    monkeypatch.setattr("opendefence_core.api.lib.certificate_requests.get_api_config", api_config.Config)
    changed = new_request(user, csr, 1)
    assert changed.spec is not None and changed.spec.duration == "1440h"
    assert certificate_identity(user)[0] == "another-instance#alpha1"


@pytest.mark.parametrize("duration", ["0h", "-1h", "4months", "", "1s"])
def test_invalid_duration(duration: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORE_API_USER_CERTIFICATE_DURATION", duration)
    with pytest.raises(ValidationError, match="user_certificate_duration"):
        api_config.Config()


def test_instance_name_fits_the_common_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """The longest accepted instance name and a generated User name give a CN of at most 64 characters."""
    with pytest.raises(ValidationError, match="at most 53"):
        Config(domain="example.org", instance="x" * 54)
    _instance(monkeypatch, "x" * 53)
    assert len(certificate_identity(make_user("user-1234"))[0]) <= 64


def test_wants_certificate() -> None:
    now = datetime.now(UTC)
    assert wants_certificate(make_user(approved_at=now))
    assert not wants_certificate(make_user())
    assert not wants_certificate(make_user(approved_at=now, revoked_at=now))


@pytest.mark.parametrize("label", [CN, "työpuhelin 2", "x" * 64])
def test_check_csr_accepts_any_label(label: str) -> None:
    """The client chooses the CN."""
    csr = check_csr(_csr(common_name=label), URI)
    assert certificate_label(csr) == label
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
        (lambda: _csr(common_name=" "), "subject"),
        (lambda: _csr(common_name="a\u202eb"), "subject"),
        (lambda: _csr(common_name=CN, unit="ops"), "subject"),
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
        "blank-label",
        "invisible-character",
        "second-name",
        "wrong-uri",
        "extra-san",
        "extra-extension",
    ],
)
def test_check_csr_rejects(pem: bytes | Callable[[], bytes], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        check_csr(pem if isinstance(pem, bytes) else pem(), URI)


async def test_one_shot_issuance_and_publication(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sign the client CSR once, keep no private key, and never rotate on rename or config change."""
    user = _approved()
    assert user.metadata is not None
    user.metadata.annotations = {"example.org/keep": "yes"}
    ctx = await _sent(user)
    await _reconcile(ctx)
    assert ctx.conditions[-1] == (CERTIFICATE_READY_CONDITION, False, "Issuing", "")
    current = await _current(ctx)
    # cert-manager signs only an approved request, and only core approves for its issuer
    assert await _request_conditions(ctx) == ["Approved"]
    assert "." not in (await _request(ctx)).model_dump_json(include={"status"})  # Whole seconds
    request = await _issued(ctx)
    await _reconcile(ctx)
    assert await _request_conditions(ctx) == ["Approved", "Ready"]  # Approved once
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
    assert (listed.name, listed.label, listed.serial, listed.fingerprint, listed.issuer) == (
        "alpha1-0",
        CN,
        credential["serial"],
        credential["fingerprintSha256"],
        "CN=test-ca",
    )
    assert (listed.not_before, listed.not_after) == (leaf.not_valid_before_utc, leaf.not_valid_after_utc)
    current.spec.callsign = "renamed"
    _instance(monkeypatch, "another-instance")
    patches = len(ctx.clients[User].patches)
    await _reconcile(ctx)
    assert len(ctx.clients[User].patches) == patches
    assert ctx.conditions[-1][2] == "Issued"


async def test_approval_waits_for_a_request() -> None:
    """An approved User without a CSR has no certificate; its CSR is then approved at once."""
    ctx = _context(_approved())
    assert await _reconcile(ctx) == "AwaitingRequest"
    await _send(ctx)
    assert await _reconcile(ctx) == "Issuing"


async def test_each_later_certificate_needs_its_own_approval() -> None:
    """The approval of the User approves one certificate; the next one waits, and then both are accepted."""
    ctx = await _sent(_approved())
    await _issue(ctx)
    await _send(ctx)
    assert await _reconcile(ctx) == "PendingApproval"
    assert (await _request(ctx)).status is None
    assert _states(ctx) == {"alpha1-0": "Issued", "alpha1-1": "PendingApproval"}
    assert await _accepted(ctx) == ["alpha1-0"]
    await _approve(ctx)
    assert await _reconcile(ctx) == "Issuing"
    await _issued(ctx)
    assert await _reconcile(ctx) == "Issued"
    assert _names(ctx, Secret) == ["alpha1-0", "alpha1-1"]
    assert await _accepted(ctx) == ["alpha1-0", "alpha1-1"]
    # The API withdraws one certificate by deleting its request
    await ctx.clients[CertificateRequest].delete("alpha1-0", namespace=CLIENT_CERT_NAMESPACE)
    await _reconcile(ctx)
    assert _states(ctx) == {"alpha1-0": "Withdrawn", "alpha1-1": "Issued"}
    assert await _accepted(ctx) == ["alpha1-1"]


async def test_request_of_a_pending_user_waits_for_approval() -> None:
    """A CSR sent before approval makes a request that nothing approves; the approval of the User approves it."""
    ctx = _context(make_user())
    assert await _reconcile(ctx) == "AwaitingRequest"
    await _send(ctx)
    assert await _reconcile(ctx) == "PendingApproval"
    waiting = await _request(ctx)
    assert (waiting.name, waiting.status) == ("alpha1-0", None)
    assert ctx.status["certificates"] == [UserCertificate(name="alpha1-0", label=CN, state="PendingApproval")]
    assert not (waiting.metadata and waiting.metadata.owner_references)  # A restore changes the UID
    # A new CSR replaces the request that waits
    await _send(ctx)
    await _reconcile(ctx)
    assert _names(ctx, CertificateRequest) == ["alpha1-1"]
    (await _current(ctx)).spec.approved_at = datetime.now(UTC)
    assert await _reconcile(ctx) == "Issuing"
    assert await _request_conditions(ctx) == ["Approved"]


async def test_request_of_a_deleted_user_with_the_same_name_is_never_taken() -> None:
    """A denied User leaves its request; the approval of a new User with that name does not sign it."""
    user = _approved()
    assert user.metadata is not None
    user.metadata.creation_timestamp = Time(datetime.now(UTC))
    ctx = _context(user)
    left = new_request(user, _request_for(user), 0)
    assert left.metadata is not None
    left.metadata.creation_timestamp = Time(datetime.now(UTC) - timedelta(days=1))
    await (await ctx.client(CertificateRequest)).create(left)
    assert await _reconcile(ctx) == "AwaitingRequest"
    assert (await _request(ctx)).status is None
    assert ctx.status["certificates"] == []
    await _send(ctx)
    await _reconcile(ctx)
    assert _names(ctx, CertificateRequest) == ["alpha1-1"]  # Its index is not used again
    assert ctx.conditions[-1][2] == "Issuing"


async def test_an_approved_request_of_a_pending_user_is_not_accepted() -> None:
    ctx = await _sent(make_user())
    await _reconcile(ctx)
    await _approve(ctx)
    await _issued(ctx)
    assert await _reconcile(ctx) == "PendingApproval"
    assert await _accepted(ctx) == []


async def test_revocation_withdraws_every_certificate() -> None:
    """The Secrets keep the record; no request stays, also not the one that waits."""
    ctx = await _sent(_approved())
    await _issue(ctx)
    await _send(ctx)
    await _reconcile(ctx)
    (await _current(ctx)).spec.revoked_at = datetime.now(UTC)
    await _reconcile(ctx)
    assert _names(ctx, CertificateRequest) == []
    assert _states(ctx) == {"alpha1-0": "Withdrawn"}
    assert await _accepted(ctx) == []
    assert ctx.conditions[-1][2] == "Revoked"


async def test_the_user_approval_is_not_used_again_after_a_restore() -> None:
    """The Secret of an earlier certificate shows that the approval of the User was used."""
    ctx = await _sent(_approved())
    await _issue(ctx)
    await ctx.clients[CertificateRequest].delete("alpha1-0", namespace=CLIENT_CERT_NAMESPACE)
    assert await _reconcile(ctx) == "AwaitingRequest"
    assert _states(ctx) == {"alpha1-0": "Withdrawn"}
    assert await _accepted(ctx) == []
    await _send(ctx)
    await _reconcile(ctx)
    assert _names(ctx, CertificateRequest) == ["alpha1-1"]  # The Secret alpha1-0 keeps the index taken
    assert ctx.conditions[-1][2] == "PendingApproval"


async def test_expiry_does_not_renew() -> None:
    ctx = await _sent(_approved())
    await _reconcile(ctx)
    await _issued(ctx, expired=True)
    await _reconcile(ctx)
    assert await _accepted(ctx) == []
    assert ctx.conditions[-1][2] == "Expired"


async def test_same_key_different_certificates_have_distinct_accepted_fingerprints() -> None:
    ctx = await _sent(_approved())
    await _reconcile(ctx)
    user = await _current(ctx)
    first = accepted_credential(user, await _issued(ctx))
    second = accepted_credential(user, await _issued(ctx))
    assert first["fingerprintSha256"] != second["fingerprintSha256"]
    assert first["issuerId"] != second["issuerId"]


@pytest.mark.parametrize("tamper", ["identity", "key", "ca"])
async def test_invalid_issuance_is_not_accepted(tamper: str) -> None:
    ctx = await _sent(_approved())
    await _reconcile(ctx)
    request = await _issued(ctx)
    user = await _current(ctx)
    if tamper == "identity":
        renamed = user.model_copy(deep=True)
        assert renamed.metadata is not None
        renamed.metadata.name = "bravo2"
        with pytest.raises(ValueError, match="does not match"):
            accepted_credential(renamed, request)
        return
    if tamper == "key":
        assert request.spec is not None
        request.spec.request = base64.b64encode(_request_for(user).encode()).decode()
    else:
        assert request.status is not None
        request.status.ca = None
    assert await _reconcile(ctx) == "InvalidCertificate"
    assert await _accepted(ctx) == []


async def test_cleanup_precedes_missing_references() -> None:
    user = _approved()
    ctx = await _sent(user)
    await _issue(ctx)
    current = await _current(ctx)
    current.spec.assigned_roles = make_user(roles=["missing"]).spec.assigned_roles
    current.spec.revoked_at = datetime.now(UTC)
    with pytest.raises(Wait):
        await reconcile_user(current, cast(Context[User], ctx))
    assert ctx.clients[CertificateRequest].deleted[-1] == (CLIENT_CERT_NAMESPACE, "alpha1-0")
    assert _names(ctx, Secret) == ["alpha1-0"]  # The record of the withdrawn certificate stays
    assert await _accepted(ctx) == []


async def test_issuance_precedes_missing_references() -> None:
    """A role that no longer exists, as after an Integration is removed, does not block a certificate."""
    user = _approved()
    user.spec.assigned_roles = make_user(roles=["missing"]).spec.assigned_roles
    ctx = await _sent(user)
    with pytest.raises(Wait):
        await reconcile_user(await _current(ctx), cast(Context[User], ctx))
    assert await _request(ctx)


async def test_a_stale_approval_of_a_revoked_user_accepts_nothing() -> None:
    """A reconcile that still sees the User as approved can approve the request, but not accept a certificate."""
    user = _approved()
    ctx = await _sent(user)
    stale = user.model_copy(deep=True)
    assert user.metadata is not None
    user.metadata.resource_version = "2"
    user.spec.revoked_at = datetime.now(UTC)
    await reconcile_certificate(stale, cast(Context[User], ctx))
    await _issued(ctx)
    with pytest.raises(ResourceConflict):
        await reconcile_certificate(stale, cast(Context[User], ctx))
    await _reconcile(ctx)
    assert _names(ctx, CertificateRequest) == []
    assert await _accepted(ctx) == []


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
    """A restore drops the status and the CertificateRequests; the Secrets give the list."""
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
    """A Secret with the name of the certificate but another certificate withdraws the credential."""
    ctx = await _sent(_approved())
    await _issue(ctx)
    ctx.clients[Secret] = FakeClient([_secret("alpha1-0", _leaf(0xBAD))])
    await _reconcile(ctx)
    assert _states(ctx) == {"alpha1-0": "InvalidCertificate"}
    assert ctx.conditions[-1][2:] == ("InvalidCertificate", "Secret alpha1-0 holds another certificate")
    assert await _accepted(ctx) == []


async def test_an_existing_secret_with_the_same_certificate_is_kept() -> None:
    """A Secret from an earlier, interrupted publication of the same certificate is accepted."""
    ctx = await _sent(_approved())
    await _issue(ctx)
    await _reconcile(ctx)  # Writes the same Secret again
    assert ctx.conditions[-1][2] == "Issued"
