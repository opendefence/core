"""CRD generation for platform resources, and the examples that use them."""

import ast
from pathlib import Path
from typing import Any

import pytest
import yaml
from cloudcoil.controller import ReconcileStatus
from cloudcoil.crd import CRD
from cloudcoil.resources import Resource
from pydantic import ValidationError

from lib_opendefence_core.models.v1alpha1 import (
    API_VERSION,
    Group,
    GroupSync,
    Integration,
    Invite,
    PlatformStatus,
    Role,
    RoleSync,
    User,
    UserSync,
)
from lib_opendefence_core.models.v1alpha1.integration import IntegrationHttpRoute, IntegrationOidc, IntegrationPort
from lib_opendefence_core.models.v1alpha1.sync import sync_state
from tests.factories import make_sync

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"
MODELS: dict[str, type[Resource]] = {
    "User": User,
    "Group": Group,
    "Role": Role,
    "Invite": Invite,
    "UserSync": UserSync,
    "GroupSync": GroupSync,
    "RoleSync": RoleSync,
    "Integration": Integration,
}


def _schema(model: type[Resource]) -> dict[str, Any]:
    return CRD(model).manifest()["spec"]["versions"][0]["schema"]["openAPIV3Schema"]


def test_library_import_boundary() -> None:
    library = Path(__file__).resolve().parents[2] / "src/lib_opendefence_core"
    for path in library.rglob("*.py"):
        tree = ast.parse(path.read_text())
        assert not any(
            (isinstance(node, ast.ImportFrom) and (node.module or "").startswith("opendefence_core"))
            or (isinstance(node, ast.Import) and any(alias.name.startswith("opendefence_core") for alias in node.names))
            for node in ast.walk(tree)
        ), path


def _version(manifest: dict[str, Any]) -> dict[str, Any]:
    return manifest["spec"]["versions"][0]


def _column_names(manifest: dict[str, Any]) -> set[str]:
    return {column["name"] for column in _version(manifest).get("additionalPrinterColumns", [])}


def _missing_descriptions(schema: dict[str, Any], path: str) -> list[str]:
    missing = [] if "description" in schema else [path]
    for name, child in schema.get("properties", {}).items():
        missing.extend(_missing_descriptions(child, f"{path}.{name}"))
    if "items" in schema:
        missing.extend(_missing_descriptions(schema["items"], f"{path}[]"))
    return missing


def test_user_crd_is_cluster_scoped_with_status_and_aliases() -> None:
    """User CRD is cluster-scoped, has a status subresource, and uses wire aliases."""
    manifest = CRD(User).manifest()
    assert manifest["metadata"]["name"] == "users.platform.opendefence.fi"
    assert manifest["spec"]["group"] == "platform.opendefence.fi"
    assert manifest["spec"]["scope"] == "Cluster"
    assert manifest["spec"]["names"]["shortNames"] == ["oduser"]
    assert _version(manifest)["name"] == "v1alpha1"
    assert _version(manifest)["subresources"] == {"status": {}}
    spec = _schema(User)["properties"]["spec"]["properties"]
    status = _schema(User)["properties"]["status"]["properties"]
    assert "publicKey" not in spec
    assert "publicKey" in status
    assert "assignedRoles" in spec
    assert "callsign" in spec
    assert spec["callsign"]["pattern"] == r"^[A-Za-z0-9][A-Za-z0-9_]{2,29}$"
    assert spec["certificateApprovedAt"]["format"] == "date-time"
    assert "certificateApprovedAt" not in _schema(User)["properties"]["spec"]["required"]
    assert {"Callsign", "Revoked", "Approved", "Age"} <= _column_names(manifest)
    assert "syncs" in status


def test_user_callsign_can_change() -> None:
    """Callsign can change without changing the immutable resource name or UID."""
    assert "x-kubernetes-validations" not in _schema(User)


@pytest.mark.parametrize(
    ("model", "plural", "short", "ref", "column"),
    [
        (UserSync, "usersyncs", "odus", "userRef", "User"),
        (GroupSync, "groupsyncs", "odgs", "groupRef", "Group"),
        (RoleSync, "rolesyncs", "odrs", "roleRef", "Role"),
    ],
)
def test_sync_crds_are_namespaced_with_sync_columns(
    model: type[Resource], plural: str, short: str, ref: str, column: str
) -> None:
    """Each Sync kind is namespaced, has a status subresource, and prints the resource it names and Synced."""
    manifest = CRD(model).manifest()
    assert manifest["metadata"]["name"] == f"{plural}.platform.opendefence.fi"
    assert manifest["spec"]["scope"] == "Namespaced"
    assert manifest["spec"]["names"]["shortNames"] == [short]
    assert _version(manifest)["subresources"] == {"status": {}}
    assert ref in _schema(model)["properties"]["spec"]["properties"]
    assert {"conditions", "syncedGeneration"} <= set(_schema(model)["properties"]["status"]["properties"])
    assert {column, "Synced", "Age"} <= _column_names(manifest)


@pytest.mark.parametrize("model", [User, Group, Role])
def test_synced_kinds_list_their_syncs(model: type[Resource]) -> None:
    """status.syncs is a list-map keyed by the namespace and the name of each Sync."""
    syncs = _schema(model)["properties"]["status"]["properties"]["syncs"]
    assert syncs["x-kubernetes-list-map-keys"] == ["namespace", "name"]
    assert syncs["items"]["properties"]["state"]["enum"] == ["Synced", "Pending", "Failed"]


@pytest.mark.parametrize(
    ("model", "plural", "short"),
    [
        (Group, "groups", "odgroup"),
        (Role, "roles", "odrole"),
        (Invite, "invites", "odinvite"),
        (Integration, "integrations", "odintegration"),
    ],
)
def test_group_role_invite_crds(model: type[Resource], plural: str, short: str) -> None:
    """Remaining kinds share the API group, cluster scope, and status subresource."""
    manifest = CRD(model).manifest()
    assert manifest["spec"]["group"] == API_VERSION.split("/")[0]
    assert manifest["spec"]["scope"] == "Cluster"
    assert manifest["spec"]["names"]["plural"] == plural
    assert manifest["spec"]["names"]["shortNames"] == [short]
    assert "status" in _version(manifest)["subresources"]


@pytest.mark.parametrize("model", [Group, Role, Integration])
def test_specs_do_not_repeat_metadata_name(model: type[Resource]) -> None:
    """These kinds are identified by metadata.name alone."""
    assert "name" not in _schema(model)["properties"]["spec"]["properties"]


@pytest.mark.parametrize("model", MODELS.values())
def test_all_custom_resource_fields_have_descriptions(model: type[Resource]) -> None:
    """Spec and status schemas describe every field exposed in the CRDs."""
    properties = _schema(model)["properties"]
    assert _missing_descriptions(properties["spec"], "spec") == []
    assert _missing_descriptions(properties["status"], "status") == []


@pytest.mark.parametrize("model", MODELS.values())
def test_crds_share_the_opendefence_category(model: type[Resource]) -> None:
    """`kubectl get opendefence` lists every platform kind."""
    assert CRD(model).manifest()["spec"]["names"]["categories"] == ["opendefence"]


@pytest.mark.parametrize("model", MODELS.values())
def test_condition_status_allows_only_the_kubernetes_values(model: type[Resource]) -> None:
    """The API server rejects a condition status such as `true`, which no reader counts as True."""
    condition = _schema(model)["properties"]["status"]["properties"]["conditions"]["items"]
    assert condition["properties"]["status"]["enum"] == ["True", "False", "Unknown"]


@pytest.mark.parametrize("model", [User, Group, Role, Invite, Integration])
def test_reconciled_kinds_print_the_ready_condition(model: type[Resource]) -> None:
    """kubectl shows Ready for the kinds that the controller reconciles."""
    columns = {column["name"]: column for column in _version(CRD(model).manifest())["additionalPrinterColumns"]}
    assert columns["Ready"]["jsonPath"] == '.status.conditions[?(@.type=="Ready")].status'


def test_status_model_leaves_the_status_report_to_the_controller() -> None:
    """Cloudcoil reports status by itself for a ReconcileStatus model, also in the controller of an integration.

    That controller would write the status of a kind that core owns, and would ignore changes that are only in the status.
    """
    assert not issubclass(PlatformStatus, ReconcileStatus)


def test_invite_status_does_not_duplicate_spec_references() -> None:
    """Invite status only reports common reconciliation state."""
    properties = _schema(Invite)["properties"]["status"]["properties"]
    assert "effectiveGroups" not in properties
    assert "effectiveRoles" not in properties


def _example_documents() -> list[tuple[Path, dict[str, Any]]]:
    return [
        (path, document)
        for path in sorted(EXAMPLES.rglob("*.yaml"))
        for document in yaml.safe_load_all(path.read_text())
        if document is not None
    ]


def test_examples_parse_as_typed_resources() -> None:
    """Every example object validates against its model."""
    kinds: dict[str, int] = {}
    for path, document in _example_documents():
        if "kind" not in document:
            continue  # A patch, checked below
        parsed = MODELS[document["kind"]].model_validate(document)
        assert parsed.metadata is not None and parsed.metadata.name, path
        kinds[document["kind"]] = kinds.get(document["kind"], 0) + 1
    assert kinds == {"Role": 3, "Group": 1, "User": 2, "Invite": 4, "UserSync": 1, "Integration": 1}


def test_approve_patch_applies_to_a_user() -> None:
    """examples/users/approve.yaml is a merge patch that approves a User."""
    patch = yaml.safe_load((EXAMPLES / "users" / "approve.yaml").read_text())
    user = next(document for _, document in _example_documents() if document.get("kind") == "User")
    approved = User.model_validate({**user, "spec": {**user["spec"], **patch["spec"]}})
    assert approved.spec.approved_at is not None


@pytest.mark.parametrize("field", ["path", "stripPrefix", "blockedPaths"])
@pytest.mark.parametrize(
    ("value", "accepted"),
    [
        ("/", True),
        ("/_matrix", True),
        ("/.well-known/matrix", True),
        ("/integrations/matrix/auth", True),
        ("/a`) || Host(`evil", False),
        ("/with space", False),
        ("/percent%2f", False),
        ("relative", False),
    ],
)
def test_route_paths_hold_only_url_path_characters(field: str, value: str, accepted: bool) -> None:
    """A route path that could change a Traefik rule is refused."""
    route: dict[str, Any] = {"domain": "Public", "path": "/", "service": "web", "port": 8080}
    route[field] = [value] if field == "blockedPaths" else value
    if accepted:
        assert IntegrationHttpRoute.model_validate(route)
    else:
        with pytest.raises(ValidationError):
            IntegrationHttpRoute.model_validate(route)


@pytest.mark.parametrize(
    ("field", "value", "accepted"),
    [
        ("path", "^/_example/(v1|v2)/(login|logout)$", True),
        ("path", "^/a`) || Host(`evil", False),
        ("path", "^/with space$", False),
        ("path", "^example", False),
        ("stripPrefix", "^/_example/(v1|v2)", False),
    ],
)
def test_route_path_can_be_a_regex(field: str, value: str, accepted: bool) -> None:
    """Only path takes a regex. It starts with ^/ and holds no backtick and no whitespace."""
    route = {"domain": "Public", "path": "/_example", "service": "web", "port": 8080, field: value}
    if accepted:
        assert IntegrationHttpRoute.model_validate(route)
    else:
        with pytest.raises(ValidationError):
            IntegrationHttpRoute.model_validate(route)


def test_integration_port_needs_a_public_port() -> None:
    """A port with no publicPort, or with one below 1024, is refused."""
    port = {"name": "feed", "protocol": "UDP", "service": "media", "port": 5000}
    for refused in (port, {**port, "publicPort": 80}):
        with pytest.raises(ValidationError):
            IntegrationPort.model_validate(refused)
    assert IntegrationPort.model_validate({**port, "publicPort": 5000}).public_port == 5000


@pytest.mark.parametrize(
    ("change", "accepted"),
    [
        ({}, True),
        ({"redirectUris": []}, False),
        ({"secretName": None}, False),
        ({"secretName": "Not_A_Name"}, False),  # pragma: allowlist secret
        ({"redirectUris": [{"domain": "App", "path": "^/cb"}]}, False),
        ({"redirectUris": [{"domain": "App", "path": "/cb?next=/"}]}, False),
    ],
)
def test_oidc_needs_a_secret_name_and_plain_redirect_paths(change: dict[str, Any], accepted: bool) -> None:
    """A client with no redirect URI, no or an invalid Secret name, or a redirect path with a regex or a query is refused."""
    client = {"secretName": "x-oidc", "redirectUris": [{"domain": "App", "path": "/cb"}]}  # pragma: allowlist secret
    if accepted:
        assert IntegrationOidc.model_validate(client | change)
    else:
        with pytest.raises(ValidationError):
            IntegrationOidc.model_validate(client | change)


def test_sync_state_is_pending_while_the_synced_condition_is_unknown() -> None:
    """A Synced condition with status Unknown is Pending."""
    sync = make_sync(UserSync, "user-1", synced=True, synced_generation=1)
    assert sync.status is not None
    sync.status.conditions[0].status = "Unknown"
    assert sync_state(sync, 1) == ("Pending", "")


@pytest.mark.parametrize(("reason", "message", "expected"), [("", "", ""), ("Unreachable", "", "Unreachable")])
def test_sync_state_failed_message_joins_only_the_parts_it_has(reason: str, message: str, expected: str) -> None:
    """The Failed message has no stray separator when the reason or the message is empty."""
    sync = make_sync(UserSync, "user-1", synced=False, synced_generation=None)
    assert sync.status is not None
    sync.status.conditions[0].reason = reason
    sync.status.conditions[0].message = message
    assert sync_state(sync, 1) == ("Failed", expected)
