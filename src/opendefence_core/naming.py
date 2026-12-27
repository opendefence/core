"""Names shared by the controller, the REST API, and the package manifests.

YAML under manifests/ and the Tiltfile can't import these; keep them in sync.
"""

from lib_opendefence_core.models.v1alpha1 import User

SYSTEM_NAMESPACE = "opendefence-system"
"""Namespace of the controller and the REST API."""

CLIENT_CERT_NAMESPACE = "opendefence-client-certs"
"""Namespace of the user certificates: their CertificateRequests and Secrets."""

USER_LABEL = "platform.opendefence.fi/user"
"""Label with the User name on each CertificateRequest and Secret of a user certificate."""

APPROVAL_CODE_ANNOTATION = "platform.opendefence.fi/approval-code"
"""Annotation with the code that an admin needs to approve the CertificateRequest."""

CLIENT_ISSUER = "core-client-issuer"
"""ClusterIssuer for user certificates: base's client CA, with core's OCSP URL."""

CONTROLLER_NAME = "core-controller"
"""Controller Application name: its Deployment, ServiceAccount, Service, Lease, and RBAC."""

CONTROLLER_TLS_SECRET = "core-controller-tls"  # nosec B105  # pragma: allowlist secret
"""Serving certificate of the controller's admission webhook."""

ADMIN_ROLE = "admin"
"""Role that grants full administration of the platform."""

GROUP_ADMIN_ROLE = "group-admin"
"""Role that makes a User manage each Group."""

ROLE_ADMIN_ROLE = "role-admin"
"""Role that makes a User manage each Role (ADR 0008). It gives no permissions yet."""

CORE_ROLES = {ADMIN_ROLE: "Admin", GROUP_ADMIN_ROLE: "Group admin", ROLE_ADMIN_ROLE: "Role admin"}
"""Display name of each Role that the controller creates and keeps."""

TRAEFIK_NAMESPACE = "traefik-system"
"""Namespace of Traefik and of the middlewares that every route uses."""

STRIP_IDENTITY_HEADERS_MIDDLEWARE = "strip-identity-headers"
"""Middleware that clears the identity headers a client sends."""

HSTS_MIDDLEWARE = "hsts"
"""Middleware that sets the Strict-Transport-Security header."""

PASS_CLIENT_CERT_MIDDLEWARE = "pass-client-cert"  # nosec B105
"""Middleware that sends the verified client certificate to the backend."""

DENY_MIDDLEWARE = "deny"
"""Middleware that answers 403 to every request."""

MTLS_TLS_OPTION = "core-mtls"
"""TLSOption in TRAEFIK_NAMESPACE that requires a client certificate from the client CA."""


def user_certificate_name(user: User, index: int) -> str:
    """Name of the CertificateRequest and the Secret of a user certificate in CLIENT_CERT_NAMESPACE."""
    return f"{user.name}-{index}"
