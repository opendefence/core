"""The CertificateRequests of a User: one for each CSR that the User sends."""

import base64

from cloudcoil._context import context
from cloudcoil.apimachinery import ObjectMeta
from cloudcoil.models.cert_manager.v1 import CertificateRequest, CertificateRequestSpec, IssuerRef

from lib_opendefence_core.models.v1alpha1 import User
from opendefence_core.api.config import get_api_config
from opendefence_core.api.lib.codes import APPROVAL_CODE_LENGTH, generate_code
from opendefence_core.certificates import certificate_index, set_approved
from opendefence_core.naming import (
    APPROVAL_CODE_ANNOTATION,
    CLIENT_CERT_NAMESPACE,
    CLIENT_ISSUER,
    USER_LABEL,
    user_certificate_name,
)


def new_request(user: User, csr: str, index: int) -> CertificateRequest:
    """One immutable signing request for the PEM CSR. It waits for approval.

    It has no owner: only the name and the label link it to the User.
    """
    return CertificateRequest(
        metadata=ObjectMeta(
            name=user_certificate_name(user, index),
            namespace=CLIENT_CERT_NAMESPACE,
            labels={USER_LABEL: user.name or ""},
            annotations={APPROVAL_CODE_ANNOTATION: generate_code(APPROVAL_CODE_LENGTH)},
        ),
        spec=CertificateRequestSpec(
            request=base64.b64encode(csr.encode()).decode(),
            duration=get_api_config().user_certificate_duration,
            usages=["digital signature", "client auth"],
            issuer_ref=IssuerRef(name=CLIENT_ISSUER, kind="ClusterIssuer", group="cert-manager.io"),
        ),
    )


async def list_requests(user: User) -> dict[int, CertificateRequest]:
    """The user's CertificateRequests by index."""
    listed = await CertificateRequest.async_list(
        namespace=CLIENT_CERT_NAMESPACE, label_selector=f"{USER_LABEL}={user.name}"
    )
    found = {certificate_index(user, request.name): request async for request in listed}
    return {index: request for index, request in found.items() if index is not None}


def approval_code(request: CertificateRequest) -> str:
    """The code that an admin needs to approve the request."""
    return ((request.metadata.annotations if request.metadata else None) or {}).get(APPROVAL_CODE_ANNOTATION, "")


async def create_request(user: User, csr: str) -> CertificateRequest:
    """The request for this CSR, created unless it exists. Raise ResourceConflict if another CSR took the name."""
    requests = await list_requests(user)
    new = new_request(user, csr, _next_index(user, requests))
    for request in requests.values():
        if request.spec and new.spec and request.spec.request == new.spec.request:
            return request
    await new.async_create()
    return new


async def approve_request(request: CertificateRequest, admin: User) -> None:
    """Approve the request for the admin. Raise ResourceConflict if it changed since it was read."""
    set_approved(request, f"Approved by {admin.name}")
    await request.async_update_status()


async def withdraw_request(request: CertificateRequest) -> None:
    """Delete the request, so that the controller withdraws its certificate. Fail if it changed since it was read."""
    client = await context.active_config.async_client_for(CertificateRequest)
    await client.delete(request.name or "", request.namespace, resource_version=request.resource_version)


def _next_index(user: User, requests: dict[int, CertificateRequest]) -> int:
    """One more than the highest index. The status also lists the certificates whose request is gone."""
    names = [entry.name for entry in user.status.certificates] if user.status else list[str]()
    listed = [index for name in names if (index := certificate_index(user, name)) is not None]
    return max([*requests, *listed], default=-1) + 1
