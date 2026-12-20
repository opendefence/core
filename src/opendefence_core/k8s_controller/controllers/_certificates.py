"""One-shot user certificates from client CSRs, the public accepted-credential projection, and the certificate list.

Each user certificate is a CertificateRequest and, once issued, a Secret, both named `<user name>-<index>`.
Old ones stay. The Secrets have no owner, so they outlive a restore, and the User status list is built from them.
"""

import base64
import hashlib
import json
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any

from cloudcoil.apimachinery import ObjectMeta
from cloudcoil.controller import Context
from cloudcoil.errors import ResourceConflict, ResourceNotFound
from cloudcoil.models.cert_manager.v1 import (
    CertificateRequest,
    CertificateRequestSpec,
    CertificateRequestStatus,
    Condition,
    IssuerRef,
)
from cloudcoil.models.kubernetes.core.v1 import Secret
from cloudcoil.patches import diff
from cloudcoil.resources import Resource
from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization

from lib_opendefence_core.models.v1alpha1 import (
    ACCEPTED_CREDENTIALS_ANNOTATION,
    CERTIFICATE_READY_CONDITION,
    User,
    UserCertificate,
)
from opendefence_core.certificates import (
    APPROVAL_ANNOTATION,
    PENDING_REASON,
    approval_used,
    certificate_approval,
    certificate_identity,
    check_csr,
    wants_certificate,
)
from opendefence_core.k8s_controller.config import get_controller_config
from opendefence_core.naming import CLIENT_CERT_NAMESPACE, CLIENT_ISSUER, USER_LABEL, user_certificate_name

REVOKED_REASON = "Revoked"
AWAITING_REQUEST_REASON = "AwaitingRequest"
INVALID_REQUEST_REASON = "InvalidRequest"
ISSUING_REASON = "Issuing"
ISSUED_REASON = "Issued"
EMPTY_CREDENTIALS = '{"version":1,"accepted":[]}'


def new_request(user: User, csr: str, index: int) -> CertificateRequest:
    """One immutable signing request for the user's PEM CSR. No approval has taken it yet."""
    return CertificateRequest(
        metadata=ObjectMeta(
            name=user_certificate_name(user, index),
            namespace=CLIENT_CERT_NAMESPACE,
            labels={USER_LABEL: user.name or ""},
        ),
        spec=CertificateRequestSpec(
            request=base64.b64encode(csr.encode()).decode(),
            duration=get_controller_config().user_certificate_duration,
            usages=["digital signature", "client auth"],
            issuer_ref=IssuerRef(name=CLIENT_ISSUER, kind="ClusterIssuer", group="cert-manager.io"),
        ),
    )


def public_key_fingerprint(certificate: str) -> str:
    """Keep the existing publicKey status contract: SHA-256 of the leaf SPKI, from a base64 PEM chain."""
    leaf = x509.load_pem_x509_certificates(base64.b64decode(certificate, validate=True))[0]
    return hashlib.sha256(_spki(leaf)).hexdigest()


def _spki(item: x509.Certificate | x509.CertificateSigningRequest) -> bytes:
    """DER SubjectPublicKeyInfo of a certificate or CSR, for comparing keys."""
    return item.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def accepted_credential(user: User, request: CertificateRequest) -> dict[str, str]:
    """Verify issuance against the approved request before publishing public metadata."""
    _check_user(user, request)
    if _approval_of(request) != certificate_approval(user).astimezone(UTC).isoformat():
        raise ValueError("Certificate material belongs to another approval")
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


async def _patch_user(
    user: User, ctx: Context[User], annotations: dict[str, str], *, clear_request: bool = False
) -> User:
    """Write controller annotations and optionally take the pending CSR, in one guarded patch."""
    desired = user.model_copy(deep=True)
    if desired.metadata is None:
        raise ValueError(f"User {user.name} has no metadata")
    annotations = {
        key: value
        for key, value in annotations.items()
        if value != EMPTY_CREDENTIALS or key in (desired.metadata.annotations or {})
    }
    if annotations:
        desired.metadata.annotations = {**(desired.metadata.annotations or {}), **annotations}
    if clear_request:
        desired.spec.certificate_signing_request = None
    operations = diff(user, desired)
    if not operations:
        return user
    client = await ctx.client(User)
    return await client.patch(user, operations)


async def reconcile_certificate(user: User, ctx: Context[User]) -> None:
    """Issue and accept the user certificate, then list every certificate of the user in the status."""
    # List the Secrets once; _keep adds the Secret it creates
    secrets = await _listed(ctx, Secret, user)
    await _issue(user, ctx, secrets)
    ctx.set_status(certificates=_certificates(secrets))


async def _issue(user: User, ctx: Context[User], secrets: dict[int, Secret]) -> None:
    """Make one request for each client CSR and approve it under one approval; never regenerate credentials."""
    if user.spec.revoked_at is not None:
        # Withdraw acceptance before cleanup, even if deletion later fails
        await _unavailable(user, ctx, REVOKED_REASON, clear_request=True)
        await remove_certificate(user, ctx)
        return
    requests = await _listed(ctx, CertificateRequest, user)
    waiting = _waiting(user, requests)
    used = wants_certificate(user) and approval_used(user)
    pending = user.spec.certificate_signing_request
    if pending is not None:
        # A used approval signs nothing more, and a User has at most one request that waits (ADR 0003)
        if waiting is None and not used:
            try:
                check_csr(pending.encode(), *certificate_identity(user))
            except ValueError as exc:
                await _unavailable(user, ctx, INVALID_REQUEST_REASON, message=str(exc))
                return
            # A Secret outlives its CertificateRequest, so its index stays taken too
            index = max([*requests, *secrets], default=-1) + 1
            # Created without an owner: only the name and the label link it to the User (ADR 0003)
            waiting = await (await ctx.client(CertificateRequest)).create(new_request(user, pending, index))
        user = await _patch_user(user, ctx, {}, clear_request=True)
    if not wants_certificate(user):
        await _unavailable(user, ctx, PENDING_REASON if waiting else AWAITING_REQUEST_REASON)
        return
    if used:
        request = _current_request(user, requests)
    elif waiting is None:
        await _unavailable(user, ctx, AWAITING_REQUEST_REASON)
        return
    else:
        approval = certificate_approval(user).astimezone(UTC).isoformat()
        # Reserve the approval before I/O; a partial approval requires fresh approval
        user = await _patch_user(
            user, ctx, {APPROVAL_ANNOTATION: approval, ACCEPTED_CREDENTIALS_ANNOTATION: EMPTY_CREDENTIALS}
        )
        request = await _take(ctx, waiting, approval)
    if request is None:
        await _unavailable(user, ctx, "FreshApprovalRequired")
        return
    await _publish(user, ctx, await approve(ctx, request), secrets)


async def _take(ctx: Context[User], request: CertificateRequest, approval: str) -> CertificateRequest:
    """Record on the request which approval took it. No other approval accepts its certificate."""
    desired = request.model_copy(deep=True)
    if desired.metadata is None:
        raise ValueError(f"CertificateRequest {request.name} has no metadata")
    desired.metadata.annotations = {**(desired.metadata.annotations or {}), APPROVAL_ANNOTATION: approval}
    client = await ctx.client(CertificateRequest)
    return await client.patch(request, diff(request, desired))


async def approve(ctx: Context[Any], request: CertificateRequest) -> CertificateRequest:
    """Set Approved, so that cert-manager signs the request. Base lets only core approve for CLIENT_ISSUER."""
    status = request.status or CertificateRequestStatus()
    if any(c.type == "Approved" for c in status.conditions or []):
        return request
    approved = Condition(
        type="Approved",
        status="True",
        reason="ApprovedByCore",
        message="An admin approved this user certificate",
        last_transition_time=datetime.now(UTC),
    )
    request.status = status.model_copy(update={"conditions": [*(status.conditions or []), approved]})
    client = await ctx.client(CertificateRequest)
    return await client.update_status(request)


async def _publish(user: User, ctx: Context[User], request: CertificateRequest, secrets: dict[int, Secret]) -> None:
    """Accept the issued certificate only once it is verified and valid now."""
    certificate = request.status.certificate if request.status else None
    ready = request.status is not None and any(
        c.type == "Ready" and c.status == "True" for c in request.status.conditions or []
    )
    if certificate is None or not ready:
        await _unavailable(user, ctx, ISSUING_REASON)
        return
    try:
        credential = accepted_credential(user, request)
        await _keep(user, ctx, request.name or "", certificate, secrets)
    except ValueError, x509.ExtensionNotFound:
        await _unavailable(user, ctx, "InvalidCertificate")
        raise
    now = datetime.now(UTC)
    if not datetime.fromisoformat(credential["notBefore"]) <= now < datetime.fromisoformat(credential["notAfter"]):
        await _unavailable(user, ctx, "CertificateOutsideValidity")
        return
    await _patch_user(
        user,
        ctx,
        {ACCEPTED_CREDENTIALS_ANNOTATION: json.dumps({"version": 1, "accepted": [credential]}, separators=(",", ":"))},
    )
    ctx.set_status(public_key=public_key_fingerprint(certificate))
    ctx.condition(CERTIFICATE_READY_CONDITION, True, reason=ISSUED_REASON)


async def _unavailable(
    user: User, ctx: Context[User], reason: str, *, message: str = "", clear_request: bool = False
) -> None:
    """Withdraw the accepted credential and set CertificateReady to False with this reason."""
    await _patch_user(user, ctx, {ACCEPTED_CREDENTIALS_ANNOTATION: EMPTY_CREDENTIALS}, clear_request=clear_request)
    ctx.set_status(public_key=None)
    ctx.condition(CERTIFICATE_READY_CONDITION, False, reason=reason, message=message)


def _check_user(user: User, resource: Resource) -> None:
    """Raise unless the name and the label of the resource are those of this User."""
    labels = (resource.metadata.labels if resource.metadata else None) or {}
    if not (resource.name or "").startswith(f"{user.name}-") or labels.get(USER_LABEL) != user.name:
        raise ValueError(f"Refusing unrelated {resource.kind} {resource.name}")


async def _listed[R: CertificateRequest | Secret](ctx: Context[User], resource: type[R], user: User) -> dict[int, R]:
    """The user's resources of this kind in CLIENT_CERT_NAMESPACE, by the index in their name `<user name>-<index>`."""
    client = await ctx.client(resource)
    prefix = f"{user.name}-"
    found: dict[int, R] = {}
    async for obj in await client.list(namespace=CLIENT_CERT_NAMESPACE, label_selector=f"{USER_LABEL}={user.name}"):
        index = (obj.name or "").removeprefix(prefix)
        if (obj.name or "").startswith(prefix) and index.isascii() and index.isdigit():
            found[int(index)] = obj
    return found


def _approval_of(request: CertificateRequest) -> str | None:
    """The approval that took this request, or None while it waits."""
    return ((request.metadata.annotations if request.metadata else None) or {}).get(APPROVAL_ANNOTATION)


def _waiting(user: User, requests: dict[int, CertificateRequest]) -> CertificateRequest | None:
    """The newest request that no approval has taken, or None.

    A denied User is deleted and leaves its request, and a new User can get the same name.
    A request that is older than the User is thus never taken.
    """
    born = user.metadata.creation_timestamp if user.metadata else None
    for _, request in sorted(requests.items(), reverse=True):
        made = request.metadata.creation_timestamp if request.metadata else None
        if not _approval_of(request) and not (born and made and made.root < born.root):
            return request
    return None


def _current_request(user: User, requests: dict[int, CertificateRequest]) -> CertificateRequest | None:
    """The request of the consumed approval, or None. Each approval takes at most one request."""
    consumed = (user.metadata.annotations or {}).get(APPROVAL_ANNOTATION) if user.metadata else None
    return next(
        (r for _, r in sorted(requests.items(), reverse=True) if consumed and _approval_of(r) == consumed), None
    )


async def _keep(user: User, ctx: Context[User], name: str, certificate: str, secrets: dict[int, Secret]) -> None:
    """Write the issued leaf certificate, without a private key (ADR 0003), to an immutable Secret with no owner.

    Add the new Secret to `secrets`, the user's listed Secrets by index.
    Raise if a Secret with this name already holds another certificate: it is planted or stale.
    """
    leaf = x509.load_pem_x509_certificates(base64.b64decode(certificate, validate=True))[0]
    secret = Secret(
        metadata=ObjectMeta(name=name, namespace=CLIENT_CERT_NAMESPACE, labels={USER_LABEL: user.name or ""}),
        type="Opaque",
        immutable=True,
        data={"tls.crt": base64.b64encode(leaf.public_bytes(serialization.Encoding.PEM)).decode()},
    )
    index = int(name.rsplit("-", 1)[1])
    client = await ctx.client(Secret)
    try:
        secrets[index] = await client.create(secret)
    except ResourceConflict:
        # The controller may only list Secrets, not get them
        existing = secrets.get(index)
        if existing is None or existing.data != secret.data:
            raise ValueError(f"Secret {name} holds another certificate") from None


def _certificates(secrets: dict[int, Secret]) -> list[UserCertificate]:
    """Every certificate of the user, from the Secrets; a Secret without a readable certificate is skipped."""
    listed: list[UserCertificate] = []
    for _, secret in sorted(secrets.items()):
        try:
            leaf = x509.load_pem_x509_certificate(base64.b64decode((secret.data or {})["tls.crt"], validate=True))
        except KeyError, ValueError:
            continue
        listed.append(
            UserCertificate(
                name=secret.name or "",
                serial=format(leaf.serial_number, "x"),
                not_before=leaf.not_valid_before_utc,
                not_after=leaf.not_valid_after_utc,
            )
        )
    return listed


async def remove_certificate(user: User, ctx: Context[User]) -> None:
    """Delete the request of the consumed approval and each request that waits. The Secrets stay."""
    requests = await _listed(ctx, CertificateRequest, user)
    client = await ctx.client(CertificateRequest)
    for existing in (_current_request(user, requests), _waiting(user, requests)):
        if existing is None:
            continue
        if existing.metadata is None or not existing.metadata.uid or not existing.name:
            raise ValueError(f"CertificateRequest {existing.name} has no UID")
        _check_user(user, existing)
        with suppress(ResourceNotFound):
            await client.delete(name=existing.name, namespace=CLIENT_CERT_NAMESPACE, uid=existing.metadata.uid)
