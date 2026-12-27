"""Certificate endpoints: users send CSRs, download the issued chain, and withdraw certificates."""

import base64
from datetime import UTC, datetime

from cloudcoil.errors import ResourceConflict, ResourceNotFound
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import Response

from lib_opendefence_core.logging import get_logger
from opendefence_core.api.dependencies import JWTUser, LoginFingerprint, MTLSUser, admin_user, is_admin
from opendefence_core.api.lib.certificate_requests import create_request, list_requests, withdraw_request
from opendefence_core.api.lib.uids import ObjectId
from opendefence_core.api.lib.users import list_users
from opendefence_core.api.lookups import user_or_404
from opendefence_core.api.routes.certificates.schema import (
    CSR_RESPONSES,
    PEM_MEDIA_TYPE,
    PEM_RESPONSES,
    CsrRequest,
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


@router.post("/{name}/withdraw", status_code=status.HTTP_204_NO_CONTENT)
async def withdraw_certificate(name: str, caller: MTLSUser, login: LoginFingerprint) -> None:
    """Withdraw one certificate for good: the caller's own, or that of any user as an admin.

    Never the one that the caller is logged in with. A certificate that waits for approval is rejected.
    """
    users = await list_users() if is_admin(caller) else [caller]
    owner = next((user for user in users if user.name == name.rpartition("-")[0]), None)
    listed = owner.status.certificates if owner and owner.status else ()
    certificate = next((entry for entry in listed if entry.name == name), None)
    if owner is None or certificate is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    if certificate.fingerprint == login:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="You are logged in with this certificate.")
    request = next((item for item in (await list_requests(owner)).values() if item.name == name), None)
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
async def submit_csr(request: CsrRequest, user: JWTUser) -> None:
    """Create a CertificateRequest for the caller's CSR. It waits for approval (ADR 0003)."""
    if user.spec.revoked_at is not None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="User is revoked.")
    try:
        check_csr(request.csr.encode(), *certificate_identity(user))
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    try:
        await create_request(user, request.csr)
    except ResourceConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Another CSR was sent at the same time; retry.") from exc
    logger.audit("User %s submitted a CSR", user.name)


@router.get("/chain.pem", response_class=Response, responses=PEM_RESPONSES)
async def get_certificate(user: JWTUser) -> Response:
    """Download the chain of the caller's newest certificate once the controller has accepted it."""
    not_issued = HTTPException(status.HTTP_409_CONFLICT, detail="Certificate not issued yet.")
    if not wants_certificate(user) or user.status is None:
        raise not_issued
    requests = await list_requests(user)
    issued = requests[max(requests)] if requests else None
    if issued is None or issued.status is None or not issued.status.certificate:
        raise not_issued
    serial = next((entry.serial for entry in user.status.certificates if entry.name == issued.name), None)
    if serial is None or not accepted_entry(user, int(serial, 16), datetime.now(UTC)):
        raise not_issued
    chain = base64.b64decode(issued.status.certificate) + base64.b64decode(issued.status.ca or "")
    return Response(content=chain, media_type=PEM_MEDIA_TYPE)
