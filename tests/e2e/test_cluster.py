"""End-to-end checks against the cluster that `task up` creates. Run them with `task test:e2e`."""

import base64
import json
import os
import ssl
import subprocess  # nosec B404
from pathlib import Path
from typing import Any

import httpx
import pytest

from lib_opendefence_core.models.v1alpha1 import API_VERSION, READY_CONDITION, Integration, User
from opendefence_core.api.routes.integrations.schema import IntegrationResponse
from opendefence_core.naming import SYSTEM_NAMESPACE

ROOT = Path(__file__).resolve().parents[2]
# Never the current context: these tests create objects, so they only touch the development cluster
CONTEXT = os.environ.get("KUBE_CONTEXT", "kind-opendefence-dev")
GROUP = API_VERSION.partition("/")[0]
# The objects of examples/demo.yaml that the controller reconciles. Full names, because `roles` alone is RBAC.
DEMO = [
    *(f"roles.{GROUP}/{name}" for name in ("superadmin", "group-admin", "role-admin")),
    f"groups.{GROUP}/group-admin",
    *(f"users.{GROUP}/{name}" for name in ("user-1", "user-2")),
    f"invites.{GROUP}/onboarding",
    f"integrations.{GROUP}/tak",
]


def kubectl(*args: str, stdin: str | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(  # nosec B603 B607
        ["kubectl", "--context", CONTEXT, *args], input=stdin, check=False, capture_output=True, text=True
    )
    # CalledProcessError hides stderr, which holds the reason
    assert not check or result.returncode == 0, result.stderr
    return result


def read(resource: str, name: str) -> dict[str, Any]:
    return json.loads(kubectl("get", f"{resource}.{GROUP}", name, "-o", "json").stdout)


@pytest.fixture(scope="module", autouse=True)
def demo() -> None:
    """Apply the demo objects and wait until the controller reconciles each one.

    The apply passes only if the API server accepts the CRDs and reaches every CREATE webhook.
    """
    # An integration's own package creates its namespace; the demo Integration has no package
    namespace = kubectl("create", "namespace", "tak", "--dry-run=client", "-o", "yaml").stdout
    kubectl("apply", "-f", "-", stdin=namespace)
    kubectl("apply", "-f", str(ROOT / "examples" / "demo.yaml"))
    kubectl("wait", f"--for=condition={READY_CONDITION}", "--timeout=120s", *DEMO)


def test_controller_reports_the_observed_generation() -> None:
    """The controller writes status.observedGeneration with its own RBAC; the API's projection of it is then `ready`."""
    tak = Integration.model_validate(read("integrations", "tak"))
    assert tak.status is not None
    assert tak.metadata is not None
    assert tak.status.observed_generation == tak.metadata.generation
    assert IntegrationResponse.from_resource(tak, "en").state == "ready"


def test_user_gets_a_role_through_its_group() -> None:
    """user-1 holds superadmin directly and role-admin through the group group-admin."""
    user = User.model_validate(read("users", "user-1"))
    assert user.status is not None
    assert {ref.name for ref in user.status.effective_roles} == {"superadmin", "role-admin"}


def test_admission_webhook_denies_a_taken_callsign() -> None:
    """The API server calls the controller's webhook over TLS with the CA that cert-manager injects."""
    user = {"apiVersion": API_VERSION, "kind": "User", "metadata": {"name": "e2e-taken"}, "spec": {"callsign": "BOB"}}
    result = kubectl("create", "-f", "-", stdin=json.dumps(user), check=False)
    assert result.returncode != 0
    assert "admission webhook" in result.stderr
    assert "is taken by user user-1" in result.stderr


def test_api_answers_through_the_ingress() -> None:
    """Traefik serves the API on the package domain with a certificate from base's public CA."""
    domain = kubectl(
        "-n", SYSTEM_NAMESPACE, "get", "configmap", "core-config", "-o", "jsonpath={.data.CORE_DOMAIN}"
    ).stdout
    # Tilt waits for the workloads only; until this certificate is ready, Traefik serves its default one
    kubectl("-n", "traefik-system", "wait", "--for=condition=Ready", "--timeout=120s", "certificate/core-tls")
    ca = kubectl("-n", "cert-manager", "get", "secret", "public-root-secret", "-o", r"jsonpath={.data.ca\.crt}").stdout
    trust = ssl.create_default_context(cadata=base64.b64decode(ca).decode())
    assert httpx.get(f"https://{domain}/api/v3/health", verify=trust, timeout=10).status_code == 200
