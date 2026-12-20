"""The controller approves only the certificate request of the API's OCSP responder."""

from typing import cast

import pytest
from cloudcoil.apimachinery import ObjectMeta
from cloudcoil.controller import Context
from cloudcoil.models.cert_manager.v1 import CertificateRequest, CertificateRequestSpec, IssuerRef

from opendefence_core.k8s_controller.controllers.ocsp import reconcile_ocsp_request
from opendefence_core.naming import CLIENT_ISSUER, OCSP_CERTIFICATE, SYSTEM_NAMESPACE
from tests.fakes import FakeClient, FakeContext


@pytest.mark.parametrize(
    ("certificate", "issuer", "approved"),
    [
        (OCSP_CERTIFICATE, CLIENT_ISSUER, True),
        ("another", CLIENT_ISSUER, False),  # Not the responder: anything else from the client CA needs an admin
        (OCSP_CERTIFICATE, "internal-root-issuer", False),  # cert-manager approves for base's issuers
    ],
)
async def test_only_the_responder_request_is_approved(certificate: str, issuer: str, approved: bool) -> None:
    request = CertificateRequest(
        metadata=ObjectMeta(
            name=f"{certificate}-1",
            namespace=SYSTEM_NAMESPACE,
            annotations={"cert-manager.io/certificate-name": certificate},
        ),
        spec=CertificateRequestSpec(request="", issuer_ref=IssuerRef(name=issuer, kind="ClusterIssuer")),
    )
    ctx = FakeContext(clients={CertificateRequest: FakeClient([request])})
    await reconcile_ocsp_request(request, cast(Context[CertificateRequest], ctx))
    conditions = request.status.conditions if request.status else None
    assert [(c.type, c.status) for c in conditions or []] == ([("Approved", "True")] if approved else [])
