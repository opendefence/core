"""OCSP responder controller: approve the certificate request of the API's OCSP responder.

The responder certificate comes from CLIENT_ISSUER, and base lets only core approve for that issuer.
"""

from cloudcoil.controller import Context, Controller
from cloudcoil.models.cert_manager.v1 import CertificateRequest

from opendefence_core.k8s_controller.controllers._certificates import approve
from opendefence_core.naming import CLIENT_ISSUER, OCSP_CERTIFICATE, SYSTEM_NAMESPACE

ocsp = Controller(CertificateRequest, name="ocsp", namespace=SYSTEM_NAMESPACE, report_status=False, events=False)


@ocsp.reconcile()
async def reconcile_ocsp_request(request: CertificateRequest, ctx: Context[CertificateRequest]) -> None:
    """Approve a request that cert-manager made for the Certificate OCSP_CERTIFICATE."""
    annotations = (request.metadata.annotations if request.metadata else None) or {}
    if (
        request.spec is not None
        and request.spec.issuer_ref.name == CLIENT_ISSUER
        and annotations.get("cert-manager.io/certificate-name") == OCSP_CERTIFICATE
    ):
        await approve(ctx, request)
