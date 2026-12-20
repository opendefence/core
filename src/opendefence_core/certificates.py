"""User certificate rules shared by the controller and the REST API."""

import json
from collections.abc import Iterator
from datetime import datetime

from cryptography import x509
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from lib_opendefence_core.models.v1alpha1 import ACCEPTED_CREDENTIALS_ANNOTATION, User
from opendefence_core.config import get_core_config

APPROVAL_ANNOTATION = "platform.opendefence.fi/certificate-approval"
USER_URI_PREFIX = "urn:opendefence:user:"
"""The URI SAN of a user certificate is this prefix and the User name (ADR 0002)."""
PENDING_REASON = "PendingApproval"
"""CertificateReady reason while a CertificateRequest of the User waits for approval."""
MAX_COMMON_NAME = 64
"""RFC 5280 upper bound of the CN."""


def wants_certificate(user: User) -> bool:
    """Whether this user is approved and not revoked."""
    return user.spec.approved_at is not None and user.spec.revoked_at is None


def certificate_approval(user: User) -> datetime:
    """Use enrollment once; only a fresh certificate approval can advance issuance."""
    if user.spec.approved_at is None:
        raise ValueError(f"User {user.name} is not approved")
    consumed = (user.metadata.annotations or {}).get(APPROVAL_ANNOTATION) if user.metadata else None
    baseline = datetime.fromisoformat(consumed) if consumed else user.spec.approved_at
    return max(baseline, user.spec.certificate_approved_at or baseline)


def approval_used(user: User) -> bool:
    """Whether the current approval has already authorized an issuance."""
    consumed = (user.metadata.annotations or {}).get(APPROVAL_ANNOTATION) if user.metadata else None
    return consumed is not None and certificate_approval(user) <= datetime.fromisoformat(consumed)


def certificate_identity(user: User) -> tuple[str, str]:
    """The CN and the URI SAN of a user certificate: only the User name identifies the User (ADR 0002)."""
    if not user.name:
        raise ValueError("User has no name")
    return f"{get_core_config().instance}#{user.name}", f"{USER_URI_PREFIX}{user.name}"


def check_csr(pem: bytes, common_name: str, uri: str) -> x509.CertificateSigningRequest:
    """Accept only a self-signed P-256 request for exactly this identity, with no other extensions."""
    try:
        csr = x509.load_pem_x509_csr(pem)
        extensions = list(csr.extensions)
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
    if csr.subject != x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)]):
        raise ValueError(f"Certificate request subject must be CN={common_name}")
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
