"""Cloudcoil application for OpenDefence platform entities."""

import os
from collections.abc import AsyncIterator

from cloudcoil.application import Application, RBACRule, WebhookServer
from cloudcoil.controller import HealthServer
from cloudcoil.models.cert_manager.v1 import CertificateRequest
from cloudcoil.models.kubernetes.core.v1 import Secret, Service

from lib_opendefence_core.models.v1alpha1 import GroupSync, Role, RoleSync, UserSync
from opendefence_core.k8s_controller.controllers import ALL_CONTROLLERS
from opendefence_core.k8s_controller.controllers._routes import IngressRoute, Middleware
from opendefence_core.k8s_controller.controllers.roles import create_core_roles
from opendefence_core.naming import CLIENT_CERT_NAMESPACE, CONTROLLER_NAME, CONTROLLER_TLS_SECRET, SYSTEM_NAMESPACE

HEALTH_PORT = 8080

app = Application(
    CONTROLLER_NAME,
    # The Deployment sets CLOUDCOIL_NAMESPACE to its own namespace
    namespace=os.environ.get("CLOUDCOIL_NAMESPACE", SYSTEM_NAMESPACE),
    leader_election=True,
    health=HealthServer(host="0.0.0.0", port=HEALTH_PORT),  # nosec B104
    webhook=WebhookServer(tls_secret=CONTROLLER_TLS_SECRET),
    resources=(UserSync, GroupSync, RoleSync),
    rules=(
        # Owning a kind grants create and patch; delete covers what an Integration drops
        RBACRule(Role, verbs=("delete",)),
        RBACRule(
            CertificateRequest, verbs=("delete",), plural="certificaterequests", scope="Namespaced", all_namespaces=True
        ),
        # The certificate Secrets hold only public certificates; old ones are never changed or deleted
        RBACRule(
            Secret, verbs=("create", "list"), plural="secrets", scope="Namespaced", namespace=CLIENT_CERT_NAMESPACE
        ),
        RBACRule(IngressRoute, verbs=("delete",), plural="ingressroutes", scope="Namespaced", all_namespaces=True),
        RBACRule(Middleware, verbs=("delete",), plural="middlewares", scope="Namespaced", all_namespaces=True),
        RBACRule(Service, verbs=("delete",), plural="services", scope="Namespaced", all_namespaces=True),
    ),
)
for controller in ALL_CONTROLLERS:
    app.include(controller)


@app.lifespan(scope="leader")
async def leader_lifespan() -> AsyncIterator[None]:
    """Creates the core roles."""
    await create_core_roles()
    yield
