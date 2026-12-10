"""User certificates that Traefik verified and forwarded to the API."""

import base64
from datetime import UTC, datetime
from urllib.parse import unquote

from cloudcoil.errors import ResourceNotFound
from cryptography import x509
from cryptography.hazmat.primitives import hashes

from lib_opendefence_core.models.v1alpha1 import User
from opendefence_core.certificates import USER_URI_PREFIX, accepted_entry

CLIENT_CERT_HEADER = "X-Forwarded-Tls-Client-Cert"
"""Set by Traefik passTLSClientCert; strip-identity-headers removes any value the client sends."""


def leaf_certificate(value: str) -> x509.Certificate:
    """First certificate of a passTLSClientCert header: URL-escaped, comma-separated base64 DER."""
    return x509.load_der_x509_certificate(base64.b64decode(unquote(value).split(",", 1)[0], validate=True))


def _name(leaf: x509.Certificate) -> str | None:
    """User name from the `urn:opendefence:user:<name>` SAN; the CN is only a label."""
    try:
        san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound, x509.DuplicateExtension, ValueError:
        return None
    for uri in san.get_values_for_type(x509.UniformResourceIdentifier):
        if uri.startswith(USER_URI_PREFIX):
            return uri.removeprefix(USER_URI_PREFIX) or None
    return None


async def certificate_user(leaf: x509.Certificate) -> User | None:
    """The User this exact certificate is accepted for now, or None.

    The fingerprint ties the request to the certificate the controller verified,
    so a certificate that only copies the name and serial is rejected.
    """
    name = _name(leaf)
    if name is None:
        return None
    try:
        user = await User.async_get(name)
    except ResourceNotFound:
        return None
    # A name such as `alpha1/status` could reach another URL of the same User
    if user.name != name:
        return None
    entry = accepted_entry(user, leaf.serial_number, datetime.now(UTC))
    if entry is None or entry["fingerprintSha256"] != leaf.fingerprint(hashes.SHA256()).hex():
        return None
    return user
