"""Rendered controller manifests: in sync with the code, hardened, and consistent with the package."""

import json
import re
import subprocess  # nosec B404
from pathlib import Path
from typing import Any

import yaml

from opendefence_core.api.config import Config as ApiConfig
from opendefence_core.config import Config
from opendefence_core.k8s_controller.render import CONTROLLER_PATH, CRDS_PATH, IMAGE, render
from opendefence_core.naming import CLIENT_CERT_NAMESPACE, CONTROLLER_NAME, CONTROLLER_TLS_SECRET, SYSTEM_NAMESPACE

ROOT = Path(__file__).resolve().parents[2]


def _documents(path: Path) -> list[dict[str, Any]]:
    return list(yaml.safe_load_all(render()[path]))


def _kustomized(path: Path = ROOT / CONTROLLER_PATH.parent) -> list[dict[str, Any]]:
    """The controller manifests as Zarf deploys them, hardened by manifests/controller/kustomization.yaml."""
    output = subprocess.run(  # nosec B603 B607
        ["kubectl", "kustomize", str(path)], check=True, capture_output=True, text=True
    ).stdout
    return list(yaml.safe_load_all(output))


def _one(documents: list[dict[str, Any]], kind: str, namespace: str | None = None) -> dict[str, Any]:
    return next(
        document
        for document in documents
        if document["kind"] == kind and (namespace is None or document["metadata"].get("namespace") == namespace)
    )


def test_committed_manifests_are_current() -> None:
    """Run `task build:manifests` if this fails."""
    for path, content in render().items():
        assert (ROOT / path).read_text() == content, f"{path} is out of date, run `task build:manifests`"


def test_crds() -> None:
    """All eight kinds, with a mutable callsign on users."""
    crds = {document["metadata"]["name"]: document for document in _documents(CRDS_PATH)}
    assert set(crds) == {
        "users.platform.opendefence.fi",
        "groups.platform.opendefence.fi",
        "roles.platform.opendefence.fi",
        "invites.platform.opendefence.fi",
        "usersyncs.platform.opendefence.fi",
        "groupsyncs.platform.opendefence.fi",
        "rolesyncs.platform.opendefence.fi",
        "integrations.platform.opendefence.fi",
    }
    schema = crds["users.platform.opendefence.fi"]["spec"]["versions"][0]["schema"]["openAPIV3Schema"]
    assert "x-kubernetes-validations" not in schema
    assert "callsign" in schema["properties"]["spec"]["properties"]


def test_controller_deployment_is_hardened() -> None:
    """Non-root, read-only, labelled, and started through the image entrypoint."""
    deployment = _one(_kustomized(), "Deployment")
    assert deployment["metadata"]["name"] == CONTROLLER_NAME
    assert deployment["metadata"]["labels"]["app.kubernetes.io/part-of"] == "opendefence"
    pod = deployment["spec"]["template"]["spec"]
    container = pod["containers"][0]
    assert container["image"] == IMAGE
    assert "command" not in container
    assert container["args"] == ["controller", "run"]
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert container["securityContext"]["readOnlyRootFilesystem"] is True
    assert {mount["name"] for mount in container["volumeMounts"]} == {"webhook-tls", "oidc-client-key", "tmp"}
    volumes = {volume["name"]: volume for volume in pod["volumes"]}
    assert volumes["webhook-tls"]["secret"]["secretName"] == CONTROLLER_TLS_SECRET


def test_certificate_settings_are_overridable(tmp_path: Path) -> None:
    """Kustomize changes both the configured lifetime and the Deployment's hashed reference."""
    package = yaml.safe_load((ROOT / "zarf.yaml").read_text())
    controller = next(component for component in package["components"] if component["name"] == "controller")
    assert controller["manifests"] == [{"name": "controller", "kustomizations": ["manifests/controller"]}]
    base = _kustomized()
    config = _one(base, "ConfigMap")
    assert config["data"] == {"CORE_CONTROLLER_USER_CERTIFICATE_DURATION": "2880h"}
    (tmp_path / "kustomization.yaml").write_text(
        yaml.safe_dump(
            {
                "apiVersion": "kustomize.config.k8s.io/v1beta1",
                "kind": "Kustomization",
                "resources": [str((ROOT / CONTROLLER_PATH.parent).relative_to(tmp_path, walk_up=True))],
                "configMapGenerator": [
                    {
                        "name": "core-controller-config",
                        "namespace": SYSTEM_NAMESPACE,
                        "behavior": "merge",
                        "literals": ["CORE_CONTROLLER_USER_CERTIFICATE_DURATION=1440h"],
                    }
                ],
            }
        )
    )
    overlay = _kustomized(tmp_path)
    overridden = _one(overlay, "ConfigMap")
    assert overridden["data"]["CORE_CONTROLLER_USER_CERTIFICATE_DURATION"] == "1440h"
    assert overridden["metadata"]["name"] != config["metadata"]["name"]
    container = _one(overlay, "Deployment")["spec"]["template"]["spec"]["containers"][0]
    assert [source["configMapRef"]["name"] for source in container["envFrom"]] == [
        overridden["metadata"]["name"],
        "core-config",
    ]


def test_controller_rbac() -> None:
    """Leases for leader election, read-only Syncs, and no bulk read of Secrets."""
    documents = _documents(CONTROLLER_PATH)
    cluster_role = _one(documents, "ClusterRole")
    assert cluster_role["metadata"]["name"] == f"{CONTROLLER_NAME}.{SYSTEM_NAMESPACE}"
    rules = {tuple(rule["resources"]): rule["verbs"] for rule in cluster_role["rules"]}
    for plural in ("usersyncs", "groupsyncs", "rolesyncs"):
        assert rules[(plural,)] == ["get", "list", "watch"]
        assert (f"{plural}/status",) not in rules
    assert ("certificates",) not in rules
    # The OIDC Secret of each Integration. Without list and watch, the controller must know a Secret's name to read it
    assert rules[("secrets",)] == ["create", "get", "patch"]
    assert "delete" in rules[("certificaterequests",)]
    # The certificate Secrets hold only public certificates; the controller can only create and list them
    client_certs = _one(documents, "Role", CLIENT_CERT_NAMESPACE)
    assert [(rule["resources"], rule["verbs"]) for rule in client_certs["rules"]] == [(["secrets"], ["create", "list"])]
    leases = _one(documents, "Role", SYSTEM_NAMESPACE)
    assert any(rule["resources"] == ["leases"] for rule in leases["rules"])


def test_webhooks_have_ca_injected() -> None:
    """cert-manager injects the webhook CA into each webhook: Group, User, Role and Integration checks."""
    webhook = _one(_kustomized(), "ValidatingWebhookConfiguration")
    annotations = webhook["metadata"]["annotations"]
    assert annotations["cert-manager.io/inject-ca-from"] == f"{SYSTEM_NAMESPACE}/{CONTROLLER_TLS_SECRET}"
    assert all("caBundle" not in hook["clientConfig"] for hook in webhook["webhooks"])
    policies = {
        (hook["rules"][0]["resources"][0], frozenset(hook["rules"][0]["operations"])) for hook in webhook["webhooks"]
    }
    assert policies == {
        ("groups", frozenset({"CREATE", "UPDATE", "DELETE"})),
        ("users", frozenset({"CREATE", "UPDATE", "DELETE"})),
        ("roles", frozenset({"DELETE"})),
        ("integrations", frozenset({"CREATE", "UPDATE"})),
    }


def test_api_runs_the_controller_image() -> None:
    """The API Deployment pins the same image as the controller; bump-my-version updates both."""
    deployment = (ROOT / "manifests" / "api" / "deployment.yaml").read_text()
    assert re.findall(r"image: (\S+)", deployment) == [IMAGE]


def _mounted_file(deployment: dict[str, Any], name: str) -> Path:
    """The path in the container of the one file of the Secret volume with this name."""
    pod = deployment["spec"]["template"]["spec"]
    [mount] = [mount for mount in pod["containers"][0]["volumeMounts"] if mount["name"] == name]
    [volume] = [volume for volume in pod["volumes"] if volume["name"] == name]
    [item] = volume["secret"]["items"]
    return Path(mount["mountPath"]) / item["path"]


def test_deployments_mount_the_oidc_keys_where_core_reads_them() -> None:
    """Each mounted OIDC key is at the default of its setting: CORE_OIDC_CLIENT_KEY_PATH, CORE_API_OIDC_SIGNING_KEY_PATH."""
    api = yaml.safe_load((ROOT / "manifests" / "api" / "deployment.yaml").read_text())
    for deployment in (_one(_kustomized(), "Deployment"), api):
        assert _mounted_file(deployment, "oidc-client-key") == Config.model_fields["oidc_client_key_path"].default
    assert _mounted_file(api, "oidc-signing-key") == ApiConfig.model_fields["oidc_signing_key_path"].default


def test_domain_value_fits_the_certificate_common_name() -> None:
    """Zarf rejects a domain whose first label is too long for CORE_INSTANCE, before any pod starts."""
    schema = json.loads((ROOT / "values" / "values.schema.json").read_text())
    pattern = re.compile(schema["properties"]["domain"]["pattern"])
    for domain in ("opendefence.invalid", "local-dev.opendefence.fi", f"{'x' * 53}.example.org"):
        assert pattern.fullmatch(domain), domain
    for domain in (f"{'x' * 54}.example.org", "localhost", "-bad.example.org"):
        assert not pattern.fullmatch(domain), domain
