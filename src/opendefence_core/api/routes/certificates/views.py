"""Certificate endpoints: users send CSRs, download the issued chain, and withdraw certificates, and admins approve them."""

import base64
from collections.abc import Iterable
from datetime import UTC, datetime
from secrets import compare_digest

from cloudcoil.errors import ResourceConflict, ResourceNotFound
from cloudcoil.models.cert_manager.v1 import CertificateRequest
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response

from lib_opendefence_core.logging import get_logger
from lib_opendefence_core.models.v1alpha1 import User, UserCertificate
from opendefence_core.api.dependencies import AdminUser, JWTUser, LoginFingerprint, MTLSUser, admin_user, is_admin
from opendefence_core.api.lib.certificate_requests import (
    approve_request,
    create_request,
    find_request,
    withdraw_request,
)
from opendefence_core.api.lib.codes import approval_code
from opendefence_core.api.lib.uids import ObjectId
from opendefence_core.api.lib.users import list_users
from opendefence_core.api.lookups import user_or_404
from opendefence_core.api.routes.certificates.schema import (
    CSR_RESPONSES,
    PEM_MEDIA_TYPE,
    PEM_RESPONSES,
    ApproveCertificateRequest,
    CsrRequest,
    CsrResponse,
    UserCertificateResponse,
)
from opendefence_core.certificates import (
    accepted_entry,
    certificate_identity,
    check_csr,
    is_approved,
    wants_certificate,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/certificates", tags=["certificates"])


@router.get("", dependencies=[Depends(admin_user)])
async def read_certificates(login: LoginFingerprint, user: ObjectId | None = None) -> list[UserCertificateResponse]:
    """The certificates of every user, or of the user with this id. Also the withdrawn ones."""
    owners = [await user_or_404(user)] if user else await list_users()
    return [entry for owner in owners for entry in UserCertificateResponse.list_of(owner, login)]


async def _certificate_or_404(
    name: str, users: Iterable[User]
) -> tuple[User, UserCertificate, CertificateRequest | None]:
    """The certificate with this name, its user, and its request unless it is withdrawn; 404 if no user lists it."""
    owner = next((user for user in users if user.name == name.rpartition("-")[0]), None)
    listed = owner.status.certificates if owner and owner.status else ()
    certificate = next((entry for entry in listed if entry.name == name), None)
    if owner is None or certificate is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    return owner, certificate, await find_request(owner, name)


@router.post("/{name}/approve", status_code=status.HTTP_204_NO_CONTENT)
async def approve_certificate(name: str, body: ApproveCertificateRequest, caller: AdminUser) -> None:
    """Approve one more certificate of an approved user, with the code that the new device shows."""
    owner, _, request = await _certificate_or_404(name, await list_users())
    if request is None or not wants_certificate(owner):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="The certificate is withdrawn, or the user is not approved or is revoked."
        )
    if not compare_digest(approval_code(request).encode(), body.approval_code.encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Invalid approval code for this certificate.")
    if is_approved(request):
        return
    try:
        await approve_request(request, caller)
    except (ResourceConflict, ResourceNotFound) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The certificate changed; retry.") from exc
    logger.audit("User certificate %s approved by %s", name, caller.name)


@router.post("/{name}/withdraw", status_code=status.HTTP_204_NO_CONTENT)
async def withdraw_certificate(name: str, caller: MTLSUser, login: LoginFingerprint) -> None:
    """Withdraw one certificate for good: the caller's own, or that of any user as an admin.

    Never the one that the caller is logged in with. A certificate that waits for approval is rejected.
    """
    _, certificate, request = await _certificate_or_404(name, await list_users() if is_admin(caller) else [caller])
    if certificate.fingerprint == login:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="You are logged in with this certificate.")
    if request is None:
        return  # Withdrawn already
    # Without its Secret, the next CSR would count as the first and need no approval of its own
    if is_approved(request) and certificate.serial is None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The certificate is not issued yet; retry.")
    try:
        await withdraw_request(request)
    except (ResourceConflict, ResourceNotFound) as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The certificate changed; retry.") from exc
    logger.audit("User certificate %s withdrawn by %s", name, caller.name)


@router.post("/csr", status_code=status.HTTP_202_ACCEPTED, responses=CSR_RESPONSES)
async def submit_csr(request: CsrRequest, user: JWTUser) -> CsrResponse:
    """Create a CertificateRequest for the caller's CSR. It waits for approval."""
    if user.spec.revoked_at is not None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="User is revoked.")
    try:
        check_csr(request.csr.encode(), certificate_identity(user)[1])
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    try:
        created = await create_request(user, request.csr)
    except ResourceConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Another CSR was sent at the same time; retry.") from exc
    logger.audit("User %s submitted a CSR", user.name)
    return CsrResponse(name=created.name or "", approval_code=approval_code(created))


@router.get("/{name}/chain.pem", response_class=Response, responses=PEM_RESPONSES)
async def get_certificate(name: str, user: JWTUser) -> Response:
    """Download the chain of the caller's certificate with this name, once the controller has accepted it."""
    issued = await find_request(user, name)
    if issued is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="The CSR was rejected or replaced.")
    not_issued = HTTPException(status.HTTP_409_CONFLICT, detail="Certificate not issued yet.")
    if not wants_certificate(user) or user.status is None:
        raise not_issued
    if issued.status is None or not issued.status.certificate:
        raise not_issued
    serial = next((entry.serial for entry in user.status.certificates if entry.name == name), None)
    if serial is None or not accepted_entry(user, int(serial, 16), datetime.now(UTC)):
        raise not_issued
    chain = base64.b64decode(issued.status.certificate) + base64.b64decode(issued.status.ca or "")
    return Response(content=chain, media_type=PEM_MEDIA_TYPE)
