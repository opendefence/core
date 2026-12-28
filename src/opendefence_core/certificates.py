"""User certificate rules shared by the controller and the REST API."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime

from cloudcoil.models.cert_manager.v1 import CertificateRequest, CertificateRequestStatus, Condition
from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from lib_opendefence_core.models.v1alpha1 import ACCEPTED_CREDENTIALS_ANNOTATION, User
from opendefence_core.config import get_core_config

USER_URI_PREFIX = "urn:opendefence:user:"
"""The URI SAN of a user certificate is this prefix and the User name (ADR 0002)."""

MAX_LABEL = 64
"""Longest CN in X.509."""


def wants_certificate(user: User) -> bool:
    """Whether this user is approved and not revoked."""
    return user.spec.approved_at is not None and user.spec.revoked_at is None


def certificate_identity(user: User) -> tuple[str, str]:
    """The default label and the URI SAN of a user certificate."""
    if not user.name:
        raise ValueError("User has no name")
    return f"{get_core_config().instance}#{user.name}", f"{USER_URI_PREFIX}{user.name}"


def certificate_label(item: x509.Certificate | x509.CertificateSigningRequest) -> str:
    """The CN. The client chose it, so it never identifies the User."""
    names = item.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    return str(names[0].value) if names else ""


def certificate_index(user: User, name: str | None) -> int | None:
    """The index in the certificate name `<user name>-<index>`, or None if it is not a certificate of this User."""
    index = (name or "").removeprefix(f"{user.name}-")
    return int(index) if index != name and index.isascii() and index.isdigit() else None


def has_condition(request: CertificateRequest, condition: str) -> bool:
    """Whether this condition of the request is True."""
    conditions = (request.status.conditions if request.status else None) or []
    return any(c.type == condition and c.status == "True" for c in conditions)


def is_approved(request: CertificateRequest) -> bool:
    """Whether an admin or the approval of the User approved this request."""
    return has_condition(request, "Approved")


def set_approved(request: CertificateRequest, message: str) -> None:
    """Set Approved, so that cert-manager signs the request. The caller writes the status."""
    status = request.status or CertificateRequestStatus()
    approved = Condition(
        type="Approved",
        status="True",
        reason="ApprovedByCore",
        message=message,
        # cert-manager only signs whole seconds
        last_transition_time=datetime.now(UTC).replace(microsecond=0),
    )
    request.status = status.model_copy(update={"conditions": [*(status.conditions or []), approved]})


def check_csr(pem: bytes, uri: str) -> x509.CertificateSigningRequest:
    """Accept only a self-signed P-256 request with a label and this URI."""
    try:
        csr = x509.load_pem_x509_csr(pem)
        extensions = list(csr.extensions)
        label = certificate_label(csr)
    except (ValueError, x509.DuplicateExtension) as exc:
        raise ValueError("Certificate request is not a valid PEM PKCS#10 request") from exc
    try:
        key = csr.public_key()
    except (ValueError, UnsupportedAlgorithm) as exc:
        raise ValueError("Certificate request key must be ECDSA P-256") from exc
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("Certificate request key must be ECDSA P-256")
    if not csr.is_signature_valid:
        raise ValueError("Certificate request signature is not valid")
    if len(csr.subject) != 1 or not 0 < len(label.strip()) == len(label) <= MAX_LABEL or not label.isprintable():
        raise ValueError(f"Certificate request subject must be only a CN of 1 to {MAX_LABEL} printable characters")
    wanted = x509.SubjectAlternativeName([x509.UniformResourceIdentifier(uri)])
    if [extension.value for extension in extensions] != [wanted]:
        raise ValueError(f"Certificate request must contain only the subjectAltName URI {uri}")
    return csr


def _valid_entries(user: User, at: datetime) -> Iterator[dict[str, str]]:
    """The user's accepted credentials that are valid at `at`."""
    if user.metadata is None:
        return
    record = json.loads((user.metadata.annotations or {}).get(ACCEPTED_CREDENTIALS_ANNOTATION, '{"accepted":[]}'))
    for entry in record["accepted"]:
        if datetime.fromisoformat(entry["notBefore"]) <= at < datetime.fromisoformat(entry["notAfter"]):
            yield entry


def accepted_entry(user: User, serial: int, at: datetime) -> dict[str, str] | None:
    """The user's accepted credential with this serial, if the user is not revoked and it is valid at `at`.

    Keyed by serial so an OCSP responder, which never sees the certificate, can use it too.
    """
    if user.spec.revoked_at is not None:
        return None
    return next((entry for entry in _valid_entries(user, at) if entry["serial"] == format(serial, "x")), None)


def has_user_certificate(user: User, at: datetime) -> bool:
    """Whether the user has an accepted user certificate that is valid at `at`."""
    return next(_valid_entries(user, at), None) is not None
