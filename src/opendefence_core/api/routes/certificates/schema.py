"""Request and response schemas for the certificates routes."""

from datetime import datetime
from typing import Any, Self

from pydantic import Field

from lib_opendefence_core.models.v1alpha1 import User, UserCertificateState
from opendefence_core.api.schema import ApiModel, ErrorResponse, UserSummary

PEM_MEDIA_TYPE = "application/x-pem-file"


class CsrRequest(ApiModel):
    """PEM PKCS#10 request with the caller's URI. The CN is the label."""

    csr: str = Field(max_length=8192)


class CsrResponse(ApiModel):
    """The CertificateRequest for the CSR. Only the sender gets the approval code."""

    name: str = Field(description="Name of the certificate. Use it to download the chain.")
    approval_code: str = Field(description="Show it to an admin, unless this is the first certificate of the user.")


class ApproveCertificateRequest(ApiModel):
    """Approval code that the device of the user showed."""

    approval_code: str = Field(min_length=1)


class UserCertificateResponse(ApiModel):
    """One certificate of a user. The serial, fingerprint, issuer and dates are null until it is issued."""

    name: str
    label: str
    user: UserSummary
    state: UserCertificateState
    current: bool = Field(description="Whether the caller is logged in with this certificate.")
    serial: str | None
    fingerprint: str | None
    issuer: str | None
    not_before: datetime | None
    not_after: datetime | None

    @classmethod
    def list_of(cls, user: User, login: str) -> list[Self]:
        """Every certificate of the User, for a caller whose certificate has the fingerprint `login`."""
        if user.status is None:
            return []
        owner = UserSummary.of(user)
        return [
            cls(**entry.model_dump(), user=owner, current=entry.fingerprint == login)
            for entry in user.status.certificates
        ]


CSR_RESPONSES: dict[int | str, dict[str, Any]] = {
    202: {"description": "CertificateRequest created, not yet signed."},
    400: {"model": ErrorResponse, "description": "Request does not match the certificate identity."},
    401: {"model": ErrorResponse, "description": "Not authenticated."},
    403: {"model": ErrorResponse, "description": "User revoked."},
    409: {"model": ErrorResponse, "description": "Another CSR was sent at the same time; retry."},
}

PEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {"content": {PEM_MEDIA_TYPE: {}}, "description": "Certificate chain, leaf first."},
    401: {"model": ErrorResponse, "description": "Not authenticated."},
    404: {"model": ErrorResponse, "description": "CSR rejected or replaced."},
    409: {"model": ErrorResponse, "description": "Certificate not issued yet."},
}
