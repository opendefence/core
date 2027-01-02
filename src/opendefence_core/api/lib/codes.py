"""Random codes and approval codes."""

import hmac
import secrets
import string

from cloudcoil.models.cert_manager.v1 import CertificateRequest
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from lib_opendefence_core.models.v1alpha1 import User
from opendefence_core.api.lib.jwt import load_key

ALPHABET = string.ascii_uppercase + string.digits
APPROVAL_CODE_LENGTH = 8


def generate_code(length: int) -> str:
    """Random code of the given length."""
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def approval_code(waiting: User | CertificateRequest) -> str:
    """Code to show to an admin for the approval. It is not stored: only the API has the key to compute it."""
    if waiting.metadata is None or not waiting.metadata.uid:
        raise ValueError("Resource has no UID")
    key = load_key().private_bytes(Encoding.DER, PrivateFormat.PKCS8, NoEncryption())
    digest = hmac.digest(key, f"approval-code:{waiting.metadata.uid}".encode(), "sha256")
    return "".join(ALPHABET[byte % len(ALPHABET)] for byte in digest[:APPROVAL_CODE_LENGTH])
