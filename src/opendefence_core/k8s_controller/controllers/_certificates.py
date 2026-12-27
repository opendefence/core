"""Approval of user certificates, the public accepted-credential projection, and the certificate list.

Each user certificate is a CertificateRequest that the API creates and, once issued, a Secret, both named `<user name>-<index>`.
The Approved condition of the CertificateRequest is the approval of that certificate.
Old ones stay. The Secrets have no owner, so they outlive a restore. The User status lists both.
"""

import base64
import hashlib
import json
from collections.abc import Iterable
from contextlib import suppress
from datetime import UTC, datetime
from typing import Final

from cloudcoil.apimachinery import ObjectMeta
from cloudcoil.controller import Context
from cloudcoil.errors import ResourceConflict, ResourceNotFound
from cloudcoil.models.cert_manager.v1 import (
    CertificateRequest,
    CertificateRequestStatus,
    Condition,
)
from cloudcoil.models.kubernetes.core.v1 import Secret
from cloudcoil.patches import diff
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization

from lib_opendefence_core.models.v1alpha1 import (
    ACCEPTED_CREDENTIALS_ANNOTATION,
    CERTIFICATE_READY_CONDITION,
    User,
    UserCertificate,
    UserCertificateState,
)
from opendefence_core.certificates import certificate_identity, certificate_index, wants_certificate
from opendefence_core.naming import CLIENT_CERT_NAMESPACE, USER_LABEL

REVOKED_REASON = "Revoked"
AWAITING_REQUEST_REASON = "AwaitingRequest"
PENDING_REASON: Final = "PendingApproval"
ISSUING_REASON: Final = "Issuing"
ISSUED_REASON: Final = "Issued"
INVALID_CERTIFICATE_REASON: Final = "InvalidCertificate"
EXPIRED_REASON: Final = "Expired"


def _spki(item: x509.Certificate | x509.CertificateSigningRequest) -> bytes:
    """DER SubjectPublicKeyInfo of a certificate or CSR, for comparing keys."""
    return item.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def accepted_credential(user: User, request: CertificateRequest) -> dict[str, str]:
    """Verify issuance against the approved request before publishing public metadata."""
    if request.spec is None or request.status is None or not request.status.certificate:
        raise ValueError("CertificateRequest has no issued certificate")
    chain = x509.load_pem_x509_certificates(base64.b64decode(request.status.certificate, validate=True))
    leaf = chain[0]
    csr = x509.load_pem_x509_csr(base64.b64decode(request.spec.request, validate=True))
    # The CN is fixed at issuance, so compare it with the CSR rather than the current config
    _, uri = certificate_identity(user)
    sans = list(leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value)
    if (
        not csr.is_signature_valid
        or _spki(leaf) != _spki(csr)
        or leaf.subject != csr.subject
        or sans != [x509.UniformResourceIdentifier(uri)]
    ):
        raise ValueError("Issued certificate does not match the approved request and identity")
    issuers = chain[1:]
    if request.status.ca:
        issuers.extend(x509.load_pem_x509_certificates(base64.b64decode(request.status.ca, validate=True)))
    for issuer in issuers:
        try:
            leaf.verify_directly_issued_by(issuer)
        except ValueError, TypeError, InvalidSignature:
            continue
        return {
            "fingerprintSha256": leaf.fingerprint(hashes.SHA256()).hex(),
            "serial": format(leaf.serial_number, "x"),
            "issuerId": f"sha256:{hashlib.sha256(_spki(issuer)).hexdigest()}",
            "notBefore": leaf.not_valid_before_utc.isoformat(),
            "notAfter": leaf.not_valid_after_utc.isoformat(),
        }
    raise ValueError("Issued certificate has no verifiable issuing CA")


async def reconcile_certificate(user: User, ctx: Context[User]) -> None:
    """Approve and accept the user certificates. CertificateReady tells the state of the newest."""
    if user.spec.revoked_at is not None:
        await _revoke(user, ctx)
        return
    secrets = await _listed(ctx, Secret, user)
    listed = await _listed(ctx, CertificateRequest, user)
    await _delete_replaced(ctx, listed)
    requests = {index: request for index, request in listed.items() if not _is_older(request, user)}
    await _approve_first(user, ctx, requests, secrets)
    states, message = await _publish_approved(user, ctx, requests, secrets)
    reason = states[max(states)] if states else AWAITING_REQUEST_REASON
    ctx.condition(CERTIFICATE_READY_CONDITION, reason == ISSUED_REASON, reason=reason, message=message)
    ctx.set_status(certificates=_certificates(states, requests, secrets))


async def _revoke(user: User, ctx: Context[User]) -> None:
    """Withdraw every certificate and delete every request. The Secrets stay."""
    # Withdraw acceptance before cleanup, even if deletion later fails
    await _publish(user, ctx, [])
    await _delete(ctx, (await _listed(ctx, CertificateRequest, user)).values())
    ctx.condition(CERTIFICATE_READY_CONDITION, False, reason=REVOKED_REASON)
    ctx.set_status(certificates=_certificates({}, {}, await _listed(ctx, Secret, user)))


async def _delete_replaced(ctx: Context[User], requests: dict[int, CertificateRequest]) -> None:
    """Delete each waiting request that a newer one replaces: its key may be lost."""
    replaced = [i for i, request in requests.items() if i != max(requests) and not _is_approved(request)]
    await _delete(ctx, [requests.pop(index) for index in replaced])


async def _approve_first(
    user: User, ctx: Context[User], requests: dict[int, CertificateRequest], secrets: dict[int, Secret]
) -> None:
    """Approve the first certificate of an approved User. Each later one needs its own approval."""
    # After a restore, only the Secrets tell that the User had a certificate
    is_first = not secrets and not any(_is_approved(request) for request in requests.values())
    if not wants_certificate(user) or not requests or not is_first:
        return
    request = requests[max(requests)]
    status = request.status or CertificateRequestStatus()
    approved = Condition(
        type="Approved",
        status="True",
        reason="ApprovedByCore",
        message="An admin approved this user certificate",
        # cert-manager only signs whole seconds
        last_transition_time=datetime.now(UTC).replace(microsecond=0),
    )
    request.status = status.model_copy(update={"conditions": [*(status.conditions or []), approved]})
    client = await ctx.client(CertificateRequest)
    await client.update_status(request)


async def _publish_approved(
    user: User, ctx: Context[User], requests: dict[int, CertificateRequest], secrets: dict[int, Secret]
) -> tuple[dict[int, UserCertificateState], str]:
    """Publish each approved and verified certificate, and keep it in `secrets`.

    Return the state of each request, and the message of the newest.
    """
    accepted: list[dict[str, str]] = []
    states: dict[int, UserCertificateState] = {}
    message = ""
    for index, request in sorted(requests.items()):
        try:
            states[index], message = _progress(user, request), ""
            if states[index] == ISSUED_REASON:
                credential = accepted_credential(user, request)
                secrets[index] = await _keep(ctx, request, secrets.get(index))
                accepted.append(credential)
        except (ValueError, x509.ExtensionNotFound, ResourceConflict) as exc:
            states[index], message = INVALID_CERTIFICATE_REASON, str(exc)
    await _publish(user, ctx, accepted)
    return states, message


def _progress(user: User, request: CertificateRequest) -> UserCertificateState:
    """How far the request is, as a CertificateReady reason."""
    if not wants_certificate(user) or not _is_approved(request):
        return PENDING_REASON
    if not _has(request, "Ready"):
        return ISSUING_REASON
    leaf = _leaf(request)
    if not leaf.not_valid_before_utc <= datetime.now(UTC) < leaf.not_valid_after_utc:
        return EXPIRED_REASON
    return ISSUED_REASON


def _leaf(request: CertificateRequest) -> x509.Certificate:
    """The issued certificate, without its chain."""
    chain = (request.status.certificate if request.status else None) or ""
    return x509.load_pem_x509_certificates(base64.b64decode(chain, validate=True))[0]


async def _publish(user: User, ctx: Context[User], accepted: list[dict[str, str]]) -> None:
    """Set the accepted credentials of the User to exactly these. Fail if the User changed since it was read."""
    desired = user.model_copy(deep=True)
    if desired.metadata is None:
        raise ValueError(f"User {user.name} has no metadata")
    annotations = desired.metadata.annotations or {}
    if not accepted and ACCEPTED_CREDENTIALS_ANNOTATION not in annotations:
        return  # Nothing to withdraw
    record = json.dumps({"version": 1, "accepted": accepted}, separators=(",", ":"))
    desired.metadata.annotations = {**annotations, ACCEPTED_CREDENTIALS_ANNOTATION: record}
    if operations := diff(user, desired):
        client = await ctx.client(User)
        await client.patch(user, operations)


async def _delete(ctx: Context[User], requests: Iterable[CertificateRequest]) -> None:
    """Delete these requests."""
    client = await ctx.client(CertificateRequest)
    for request in requests:
        uid = request.metadata.uid if request.metadata else None
        with suppress(ResourceNotFound):
            await client.delete(name=request.name or "", namespace=CLIENT_CERT_NAMESPACE, uid=uid)


def _has(request: CertificateRequest, condition: str) -> bool:
    """Whether this condition of the request is True."""
    conditions = (request.status.conditions if request.status else None) or []
    return any(c.type == condition and c.status == "True" for c in conditions)


def _is_approved(request: CertificateRequest) -> bool:
    """Whether an admin or the approval of the User approved this request."""
    return _has(request, "Approved")


async def _listed[R: CertificateRequest | Secret](ctx: Context[User], resource: type[R], user: User) -> dict[int, R]:
    """The user's resources of this kind in CLIENT_CERT_NAMESPACE, by the index in their name `<user name>-<index>`."""
    client = await ctx.client(resource)
    found: dict[int, R] = {}
    async for obj in await client.list(namespace=CLIENT_CERT_NAMESPACE, label_selector=f"{USER_LABEL}={user.name}"):
        index = certificate_index(user, obj.name)
        if index is not None:
            found[index] = obj
    return found


def _is_older(request: CertificateRequest, user: User) -> bool:
    """Whether the request belongs to a deleted User that had the same name."""
    born = user.metadata.creation_timestamp if user.metadata else None
    made = request.metadata.creation_timestamp if request.metadata else None
    return bool(born and made and made.root < born.root)


async def _keep(ctx: Context[User], request: CertificateRequest, existing: Secret | None) -> Secret:
    """Keep the issued certificate, without a private key, in an immutable Secret with no owner.

    Raise if the existing Secret holds another certificate: it is planted or stale.
    """
    pem = _leaf(request).public_bytes(serialization.Encoding.PEM)
    data = {"tls.crt": base64.b64encode(pem).decode()}
    if existing is not None:
        if existing.data != data:
            raise ValueError(f"Secret {existing.name} holds another certificate")
        return existing
    labels = request.metadata.labels if request.metadata else None
    client = await ctx.client(Secret)
    return await client.create(
        Secret(
            metadata=ObjectMeta(name=request.name, namespace=CLIENT_CERT_NAMESPACE, labels=labels),
            type="Opaque",
            immutable=True,
            data=data,
        )
    )


def _certificates(
    states: dict[int, UserCertificateState], requests: dict[int, CertificateRequest], secrets: dict[int, Secret]
) -> list[UserCertificate]:
    """Every certificate of the user, from its Secret once issued. One without a request is withdrawn."""
    listed = {i: UserCertificate(name=r.name or "", state=states[i]) for i, r in requests.items()}
    for index, secret in secrets.items():
        try:
            leaf = x509.load_pem_x509_certificate(base64.b64decode((secret.data or {})["tls.crt"], validate=True))
        except KeyError, ValueError:
            continue
        listed[index] = UserCertificate(
            name=secret.name or "",
            state=states.get(index, "Withdrawn"),
            serial=format(leaf.serial_number, "x"),
            fingerprint=leaf.fingerprint(hashes.SHA256()).hex(),
            issuer=leaf.issuer.rfc4514_string(),
            not_before=leaf.not_valid_before_utc,
            not_after=leaf.not_valid_after_utc,
        )
    return [certificate for _, certificate in sorted(listed.items())]
