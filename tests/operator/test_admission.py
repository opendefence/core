"""Admission webhooks: Group parent chains and deletes, Role deletes, User callsigns and deletes, Integration paths, ports and entries."""

from typing import cast

import pytest
from cloudcoil.admission import AdmissionDenied, AdmissionRequest
from cloudcoil.resources import Resource

from lib_opendefence_core.models.v1alpha1 import (
    Group,
    Integration,
    Role,
    User,
)
from lib_opendefence_core.models.v1alpha1.integration import (
    IntegrationHttpRoute,
    IntegrationHttpsPort,
    IntegrationPort,
    ProductInfo,
    ProductModuleFederation,
    ProductUi,
)
from opendefence_core.k8s_operator.controllers.groups import validate_group
from opendefence_core.k8s_operator.controllers.integrations import (
    validate_integration_entry,
    validate_integration_paths,
    validate_integration_ports,
    validate_integration_spec_unchanged,
)
from opendefence_core.k8s_operator.controllers.roles import validate_role_delete
from opendefence_core.k8s_operator.controllers.users import validate_user_callsign, validate_user_delete
from tests.factories import make_binding, make_group, make_integration, make_invite, make_role, make_user
from tests.fakes import FakeAdmissionRequest


async def _validate_group(request: FakeAdmissionRequest[Group]) -> None:
    await validate_group(cast(AdmissionRequest[Group], request))


async def _validate_role_delete(request: FakeAdmissionRequest[Role]) -> None:
    await validate_role_delete(cast(AdmissionRequest[Role], request))


async def _validate_user_delete(request: FakeAdmissionRequest[User]) -> None:
    await validate_user_delete(cast(AdmissionRequest[User], request))


async def _validate_user_callsign(request: FakeAdmissionRequest[User]) -> None:
    await validate_user_callsign(cast(AdmissionRequest[User], request))


async def test_validate_group_allows_acyclic_parent() -> None:
    """A child may name an existing ancestor chain."""
    ancestors = [make_group("root"), make_group("engineering", parent="root")]
    await _validate_group(FakeAdmissionRequest(resource=make_group("ops", parent="engineering"), objects=ancestors))


async def test_validate_group_allows_missing_resource_snapshot() -> None:
    """DELETE-style requests with no object or name are ignored."""
    request = FakeAdmissionRequest[Group](operation="DELETE")
    await _validate_group(request)
    assert request.client_calls == 0


async def test_validate_group_allows_delete_without_children() -> None:
    """A leaf group may be deleted while its parent remains."""
    leaf = make_group("eng", parent="ops")
    await _validate_group(
        FakeAdmissionRequest(operation="DELETE", old_resource=leaf, objects=[make_group("ops"), leaf])
    )


async def test_validate_group_rejects_delete_with_children() -> None:
    """A group named as assignedParent by another group cannot be deleted."""
    parent = make_group("ops")
    children = [make_group("eng", parent="ops"), make_group("platform", parent="ops")]
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_group(
            FakeAdmissionRequest(operation="DELETE", old_resource=parent, objects=[parent, *children])
        )
    assert raised.value.reason == "StillReferenced"
    assert str(raised.value) == "Group is still named by: Group/eng, Group/platform"


@pytest.mark.parametrize(
    ("holder", "label"),
    [
        (make_user("user-1", groups=["ops"]), "User/user-1"),
        (make_invite("invite-1", groups=["ops"]), "Invite/invite-1"),
    ],
    ids=["user", "invite"],
)
async def test_validate_group_rejects_delete_while_named(holder: Resource, label: str) -> None:
    """A group that a User or an Invite names in assignedGroups cannot be deleted."""
    group = make_group("ops")
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_group(FakeAdmissionRequest(operation="DELETE", old_resource=group, objects=[group, holder]))
    assert raised.value.reason == "StillReferenced"
    assert str(raised.value) == f"Group is still named by: {label}"


async def test_validate_group_allows_delete_while_another_group_is_named() -> None:
    """Refs to other groups do not hold this group."""
    group = make_group("ops")
    others = [make_user("user-1", groups=["eng"]), make_invite("invite-1", groups=["eng"])]
    await _validate_group(FakeAdmissionRequest(operation="DELETE", old_resource=group, objects=[group, *others]))


async def test_validate_group_allows_root_group_without_client() -> None:
    """Groups with no assignedParent do not perform live reads."""
    request = FakeAdmissionRequest(resource=make_group("ops"))
    await _validate_group(request)
    assert request.client_calls == 0


async def test_validate_group_rejects_self_parent() -> None:
    """Direct self-parent is denied."""
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_group(FakeAdmissionRequest(resource=make_group("ops", parent="ops")))
    assert raised.value.reason == "SelfReference"
    assert "same object" in str(raised.value)


async def test_validate_group_rejects_two_node_cycle() -> None:
    """ops -> eng -> ops is denied."""
    request = FakeAdmissionRequest(resource=make_group("ops", parent="eng"), objects=[make_group("eng", parent="ops")])
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_group(request)
    assert raised.value.reason == "CycleDetected"
    assert "ops -> eng -> ops" in str(raised.value)


async def test_validate_group_rejects_multi_node_cycle() -> None:
    """A longer loop through the parent chain is denied."""
    chain = [make_group("b", parent="c"), make_group("c", parent="a")]
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_group(FakeAdmissionRequest(resource=make_group("a", parent="b"), objects=chain))
    assert raised.value.reason == "CycleDetected"
    assert "a -> b -> c -> a" in str(raised.value)


async def test_validate_group_rejects_entry_into_existing_cycle() -> None:
    """Attaching to a cyclic ancestor chain is denied."""
    cycle = [make_group("a", parent="b"), make_group("b", parent="a")]
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_group(FakeAdmissionRequest(resource=make_group("leaf", parent="a"), objects=cycle))
    assert raised.value.reason == "CycleDetected"
    assert "leaf -> a -> b -> a" in str(raised.value)


async def test_validate_group_rejects_missing_parent() -> None:
    """A assignedParent that does not exist is denied at admission."""
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_group(FakeAdmissionRequest(resource=make_group("ops", parent="missing")))
    assert raised.value.reason == "MissingReference"
    assert "missing" in str(raised.value)


async def test_validate_group_rejects_missing_ancestor() -> None:
    """A missing ancestor farther up the chain is denied."""
    request = FakeAdmissionRequest(
        resource=make_group("ops", parent="eng"), objects=[make_group("eng", parent="missing")]
    )
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_group(request)
    assert raised.value.reason == "MissingReference"
    assert "missing" in str(raised.value)


@pytest.mark.parametrize(
    ("holder", "label"),
    [
        (make_user("user-1", roles=["medic"]), "User/user-1"),
        (make_group("ops", roles=["medic"]), "Group/ops"),
        (make_invite("invite-1", roles=["medic"]), "Invite/invite-1"),
    ],
    ids=["user", "group", "invite"],
)
async def test_validate_role_delete_rejects_role_while_named(holder: Resource, label: str) -> None:
    """A role that a User, a Group, or an Invite names in assignedRoles cannot be deleted."""
    role = make_role("medic")
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_role_delete(FakeAdmissionRequest(operation="DELETE", old_resource=role, objects=[holder]))
    assert raised.value.reason == "StillReferenced"
    assert str(raised.value) == f"Role is still named by: {label}"


async def test_validate_role_delete_allows_integration_role_while_named() -> None:
    """An Integration-owned Role can be deleted while it is still named."""
    request = FakeAdmissionRequest(
        operation="DELETE",
        old_resource=make_role("medic", owner="tak"),
        objects=[make_user("user-1", roles=["medic"])],
    )
    await _validate_role_delete(request)
    assert request.client_calls == 0


async def test_validate_role_delete_allows_role_nothing_names() -> None:
    """Refs to other roles do not hold this role."""
    others = [make_user("user-1", roles=["pilot"]), make_group("ops", roles=["pilot"])]
    await _validate_role_delete(
        FakeAdmissionRequest(operation="DELETE", old_resource=make_role("medic"), objects=others)
    )


async def test_validate_user_callsign_allows_a_free_callsign() -> None:
    """A callsign no other user holds is admitted."""
    request = FakeAdmissionRequest(
        resource=make_user("user-1", callsign="bob"),
        objects=[make_user("user-2", callsign="charlie")],
    )
    await _validate_user_callsign(request)


async def test_validate_user_callsign_allows_keeping_its_own_callsign() -> None:
    """Updating a user does not collide with the callsign it already holds."""
    user = make_user("user-1", callsign="bob")
    await _validate_user_callsign(FakeAdmissionRequest(operation="UPDATE", resource=user, objects=[user]))


async def test_validate_user_callsign_skips_updates_that_keep_the_callsign() -> None:
    """Approve, revoke and role writes do not pay for a scan of every user."""
    user = make_user("user-1", callsign="bob")
    request = FakeAdmissionRequest(operation="UPDATE", resource=user, old_resource=user, objects=[user])
    await _validate_user_callsign(request)
    assert request.client_calls == 0


async def test_validate_user_callsign_ignores_empty_request() -> None:
    """A request carrying no object is ignored."""
    request = FakeAdmissionRequest[User]()
    await _validate_user_callsign(request)
    assert request.client_calls == 0


async def test_validate_user_callsign_rejects_a_taken_callsign() -> None:
    """Two users cannot hold one callsign, whatever they are named."""
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_user_callsign(
            FakeAdmissionRequest(
                resource=make_user("user-2", callsign="bob"),
                objects=[make_user("user-1", callsign="bob")],
            )
        )
    assert raised.value.reason == "CallsignTaken"
    assert "user-1" in str(raised.value)


async def test_validate_user_callsign_rejects_a_callsign_taken_in_another_case() -> None:
    """Callsigns are compared folded, so case alone cannot make a second user."""
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_user_callsign(
            FakeAdmissionRequest(
                resource=make_user("user-2", callsign="Bob"),
                objects=[make_user("user-1", callsign="bob")],
            )
        )
    assert raised.value.reason == "CallsignTaken"
    assert "user-1" in str(raised.value)


async def test_validate_user_callsign_skips_updates_that_only_change_case() -> None:
    """Recasing a callsign collides with nobody, so it does not scan every user."""
    user = make_user("user-1", callsign="BOB")
    request = FakeAdmissionRequest(
        operation="UPDATE",
        resource=user,
        old_resource=make_user("user-1", callsign="bob"),
        objects=[user],
    )
    await _validate_user_callsign(request)
    assert request.client_calls == 0


async def test_validate_user_callsign_rejects_a_rename_onto_a_taken_callsign() -> None:
    """A rename is still checked, so the skip cannot let a duplicate through."""
    renamed = make_user("user-2", callsign="bob")
    request = FakeAdmissionRequest(
        operation="UPDATE",
        resource=renamed,
        old_resource=make_user("user-2", callsign="charlie"),
        objects=[make_user("user-1", callsign="bob")],
    )
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_user_callsign(request)
    assert raised.value.reason == "CallsignTaken"


async def test_validate_user_delete_allows_user_nothing_names() -> None:
    """A User with no UserBindings that manages no Group may be deleted."""
    others = [make_binding("charlie", user="charlie"), make_group("ops", managers=["charlie"])]
    request = FakeAdmissionRequest(operation="DELETE", old_resource=make_user("bob"), objects=others)
    await _validate_user_delete(request)
    assert request.client_calls == 2


async def test_validate_user_delete_rejects_group_manager() -> None:
    """A User that a Group names in assignedManagers cannot be deleted."""
    managed = [make_group("ops", managers=["bob"]), make_group("eng", managers=["bob", "charlie"])]
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_user_delete(
            FakeAdmissionRequest(operation="DELETE", old_resource=make_user("bob"), objects=managed)
        )
    assert raised.value.reason == "StillReferenced"
    assert str(raised.value) == "User is still named by: Group/eng, Group/ops"


async def test_validate_user_delete_ignores_empty_delete() -> None:
    """DELETE-style requests with no object or name are ignored."""
    request = FakeAdmissionRequest[User](operation="DELETE")
    await _validate_user_delete(request)
    assert request.client_calls == 0


async def test_validate_user_delete_rejects_user_with_bindings() -> None:
    """A User named by any UserBinding cannot be deleted."""
    bindings = [make_binding("bob", user="bob", namespace="taky"), make_binding("bob", user="bob", namespace="radio")]
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_user_delete(
            FakeAdmissionRequest(operation="DELETE", old_resource=make_user("bob"), objects=bindings)
        )
    assert raised.value.reason == "StillReferenced"
    assert str(raised.value) == "User is still named by: UserBinding/radio/bob, UserBinding/taky/bob"


def _with_routes(name: str, *routes: tuple[str, str]) -> Integration:
    """Integration with one route to a made-up Service for each host and path."""
    integration = make_integration(name)
    integration.spec.network.ingress.http_routes = [
        IntegrationHttpRoute.model_validate({"host": host, "path": path, "service": "workload", "port": 8080})
        for host, path in routes
    ]
    return integration


async def _validate_integration_paths(request: FakeAdmissionRequest[Integration]) -> None:
    await validate_integration_paths(cast(AdmissionRequest[Integration], request))


async def test_integration_may_use_its_own_prefix_and_free_requestable_paths() -> None:
    """Paths below /integrations/<name>, and free /_ and /.well-known/ paths, are granted."""
    other = _with_routes("other", ("Public", "/_other"), ("App", "/_shared"))
    wanted = _with_routes(
        "example",
        ("Public", "/integrations/example"),
        ("App", "/integrations/example/api"),
        ("Public", "/_example"),
        ("Public", "/.well-known/example"),
        ("Public", "/_shared"),
    )
    await _validate_integration_paths(FakeAdmissionRequest(resource=wanted, objects=[other, wanted]))


@pytest.mark.parametrize("path", ["/integrations/other/api", "/integrations", "/api/v3/users", "/login", "/"])
async def test_integration_cannot_take_reserved_paths(path: str) -> None:
    """Another integration's prefix and the paths that core serves are refused without a lookup."""
    request = FakeAdmissionRequest(resource=_with_routes("example", ("Public", path)))
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_integration_paths(request)
    assert raised.value.reason == "PathReserved"
    assert request.client_calls == 0


@pytest.mark.parametrize("path", ["/_other/media", "/_other/media/files", "/_other"])
async def test_integration_cannot_take_a_path_that_overlaps_another(path: str) -> None:
    """A path that is equal to, below, or above another integration's path on the same host is refused."""
    other = _with_routes("other", ("Public", "/_other/media"))
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_integration_paths(
            FakeAdmissionRequest(resource=_with_routes("example", ("Public", path)), objects=[other])
        )
    assert raised.value.reason == "PathTaken"


async def test_integration_update_that_keeps_its_routes_is_not_checked() -> None:
    """A write that leaves the routes alone passes, even when a path is no longer free."""
    current = _with_routes("example", ("Public", "/_other"))
    request = FakeAdmissionRequest(
        operation="UPDATE",
        resource=current,
        old_resource=current.model_copy(deep=True),
        objects=[_with_routes("other", ("Public", "/_other"))],
    )
    await _validate_integration_paths(request)
    assert request.client_calls == 0


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("^/_example/(v1|v2)/(start|stop)$", None),
        ("^/integrations/example/(v1|v2)$", None),
        ("^/_example$", None),
        ("^/(_example|api)/v1", "PathReserved"),
        ("^/_other/media/(v1|v2)", "PathTaken"),
        ("^/_example/(v1", "InvalidPathRegex"),
    ],
)
async def test_integration_regex_path_is_checked_by_its_plain_part(path: str, reason: str | None) -> None:
    """A regex path is granted or refused by its leading plain segments, and it must compile."""
    request = FakeAdmissionRequest(
        resource=_with_routes("example", ("Public", path)),
        objects=[_with_routes("other", ("Public", "/_other/media"))],
    )
    if reason is None:
        await _validate_integration_paths(request)
    else:
        with pytest.raises(AdmissionDenied) as raised:
            await _validate_integration_paths(request)
        assert raised.value.reason == reason


@pytest.mark.parametrize(("blocked", "granted"), [("/integrations/example/api/admin", True), ("/api", False)])
async def test_integration_blocks_only_paths_below_its_route(blocked: str, granted: bool) -> None:
    """A blocked path outside its route is refused, so an integration cannot block the paths of others."""
    integration = _with_routes("example", ("Public", "/integrations/example/api"))
    integration.spec.network.ingress.http_routes[0].blocked_paths = [blocked]
    if granted:
        await _validate_integration_paths(FakeAdmissionRequest(resource=integration))
    else:
        with pytest.raises(AdmissionDenied) as raised:
            await _validate_integration_paths(FakeAdmissionRequest(resource=integration))
        assert raised.value.reason == "PathReserved"


def _with_ports(name: str, *ports: tuple[str, int] | tuple[str, int, int]) -> Integration:
    """Integration with one port to a made-up Service for each protocol, public port and optional end of a range.

    The protocol HTTPS gives an HTTPS port instead.
    """
    integration = make_integration(name)
    ingress = integration.spec.network.ingress
    ingress.ports = [
        IntegrationPort.model_validate(
            {
                "name": f"port-{index}",
                "protocol": protocol,
                "publicPort": number,
                "publicPortEnd": end[0] if end else None,
                "service": "workload",
                "port": 4000,
            }
        )
        for index, (protocol, number, *end) in enumerate(ports)
        if protocol != "HTTPS"
    ]
    ingress.https_ports = [
        IntegrationHttpsPort(name=f"https-{index}", public_port=number, service="workload", port=4000)
        for index, (protocol, number, *_) in enumerate(ports)
        if protocol == "HTTPS"
    ]
    return integration


async def _validate_integration_ports(request: FakeAdmissionRequest[Integration]) -> None:
    await validate_integration_ports(cast(AdmissionRequest[Integration], request))


async def test_integration_may_list_a_free_port() -> None:
    """A port that no other Integration lists is granted. One Integration can list a number on both protocols."""
    wanted = _with_ports("example", ("TCP", 5000), ("UDP", 5000), ("TCP", 30000))
    other = _with_ports("other", ("UDP", 5001), ("UDP", 30001))
    await _validate_integration_ports(FakeAdmissionRequest(resource=wanted, objects=[other, wanted]))


@pytest.mark.parametrize("own", [[("TCP", 5000), ("TCP", 5000)], [("TCP", 5001)], [("UDP", 5001)]])
async def test_integration_cannot_list_a_taken_port(own: list[tuple[str, int]]) -> None:
    """A protocol and port that is listed twice is refused. So is a number that another Integration lists."""
    other = _with_ports("other", ("TCP", 5001))
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_integration_ports(FakeAdmissionRequest(resource=_with_ports("example", *own), objects=[other]))
    assert raised.value.reason == "PortTaken"


async def test_integration_may_list_a_free_https_port() -> None:
    """An HTTPS port that no other Integration lists is granted, beside a UDP port with the same number."""
    wanted = _with_ports("example", ("HTTPS", 8443), ("UDP", 8443), ("HTTPS", 9443))
    other = _with_ports("other", ("HTTPS", 8444), ("TCP", 9444))
    await _validate_integration_ports(FakeAdmissionRequest(resource=wanted, objects=[other, wanted]))


@pytest.mark.parametrize(
    "own",
    [
        [("HTTPS", 8443), ("HTTPS", 8443)],
        [("HTTPS", 8443), ("TCP", 8443)],
        [("HTTPS", 8444)],
        [("HTTPS", 5001)],
        [("TCP", 8444)],
        [("UDP", 8444)],
    ],
)
async def test_integration_cannot_list_a_taken_https_port(own: list[tuple[str, int]]) -> None:
    """An HTTPS port takes its number on TCP in the Integration, and on both protocols for every other Integration."""
    other = _with_ports("other", ("HTTPS", 8444), ("UDP", 5001))
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_integration_ports(FakeAdmissionRequest(resource=_with_ports("example", *own), objects=[other]))
    assert raised.value.reason == "PortTaken"


@pytest.mark.parametrize(
    "conflict",
    [{"backendTLS": {"caSecret": "workload-tls"}}, {"clientCert": "Required"}],  # pragma: allowlist secret - a name
)
async def test_passthrough_port_cannot_set_terminating_options(conflict: dict[str, object]) -> None:
    """Traefik cannot verify a backend or demand a client certificate on a TLS stream that it does not open."""
    integration = _with_ports("example", ("HTTPS", 8443))
    port = integration.spec.network.ingress.https_ports[0]
    integration.spec.network.ingress.https_ports = [
        IntegrationHttpsPort.model_validate(
            port.model_dump(by_alias=True, exclude_none=True) | {"tls": "Passthrough"} | conflict
        )
    ]
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_integration_ports(FakeAdmissionRequest(resource=integration))
    assert raised.value.reason == "PassthroughConflict"


async def test_passthrough_port_is_granted() -> None:
    """A passthrough port with neither option is granted."""
    integration = _with_ports("example", ("HTTPS", 8443))
    integration.spec.network.ingress.https_ports[0].tls = "Passthrough"
    await _validate_integration_ports(FakeAdmissionRequest(resource=integration, objects=[integration]))


async def test_integration_may_list_a_free_port_range() -> None:
    """A range that touches no other port is granted, up to 256 ports."""
    wanted = _with_ports("example", ("UDP", 5000, 5255), ("UDP", 5256), ("TCP", 5000, 5000))
    other = _with_ports("other", ("UDP", 4990, 4999), ("TCP", 5257, 5266))
    await _validate_integration_ports(FakeAdmissionRequest(resource=wanted, objects=[other, wanted]))


@pytest.mark.parametrize(
    ("own", "reason"),
    [
        ([("UDP", 5000, 4999)], "InvalidPortRange"),
        ([("UDP", 5000, 5256)], "InvalidPortRange"),
        ([("UDP", 5000, 5010), ("UDP", 5010)], "PortTaken"),
        ([("UDP", 5990, 6000)], "PortTaken"),
        ([("UDP", 6005)], "PortTaken"),
    ],
)
async def test_integration_cannot_list_a_bad_port_range(own: list[tuple[str, int, int]], reason: str) -> None:
    """A range that is empty or too long is refused. So is a range that overlaps another port or range."""
    other = _with_ports("other", ("UDP", 6000, 6010))
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_integration_ports(FakeAdmissionRequest(resource=_with_ports("example", *own), objects=[other]))
    assert raised.value.reason == reason


async def test_integration_port_range_stays_below_the_last_backend_port() -> None:
    """A range whose backend ports go past 65535 is refused."""
    integration = _with_ports("example", ("UDP", 5000, 5010))
    integration.spec.network.ingress.ports[0].port = 65530
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_integration_ports(FakeAdmissionRequest(resource=integration))
    assert raised.value.reason == "InvalidPortRange"


async def test_integration_update_that_keeps_its_ports_is_not_checked() -> None:
    """A write that leaves the ports alone passes, even when a port is no longer free."""
    current = _with_ports("example", ("TCP", 5000), ("HTTPS", 8443))
    request = FakeAdmissionRequest(
        operation="UPDATE",
        resource=current,
        old_resource=current.model_copy(deep=True),
        objects=[_with_ports("other", ("TCP", 5000), ("HTTPS", 8443))],
    )
    await _validate_integration_ports(request)
    assert request.client_calls == 0


async def test_integration_spec_cannot_change() -> None:
    """A write that changes the spec is refused, so an integration cannot ask for more ports after its install."""
    old = make_integration("example")
    new = old.model_copy(deep=True)
    new.spec.network.ingress.ports = _with_ports("example", ("TCP", 5000)).spec.network.ingress.ports
    request = FakeAdmissionRequest(operation="UPDATE", resource=new, old_resource=old)
    with pytest.raises(AdmissionDenied) as raised:
        await validate_integration_spec_unchanged(cast(AdmissionRequest[Integration], request))
    assert raised.value.reason == "SpecImmutable"


async def test_integration_write_that_keeps_the_spec_is_granted() -> None:
    """A write that leaves the spec alone, such as a new label, is granted."""
    old = make_integration("example")
    new = old.model_copy(deep=True)
    assert new.metadata is not None
    new.metadata.labels = {"team": "comms"}
    request = FakeAdmissionRequest(operation="UPDATE", resource=new, old_resource=old)
    await validate_integration_spec_unchanged(cast(AdmissionRequest[Integration], request))


def _with_entry(name: str, entry: str) -> Integration:
    integration = make_integration(name)
    integration.spec.product_info = ProductInfo(
        ui=ProductUi(type="ModuleFederation", module_federation=ProductModuleFederation(remote_entry=entry)),
    )
    return integration


async def _validate_integration_entry(request: FakeAdmissionRequest[Integration]) -> None:
    await validate_integration_entry(cast(AdmissionRequest[Integration], request))


async def test_integration_may_name_an_entry_below_its_own_prefix() -> None:
    """An entry below /integrations/<name> is granted, and so is an Integration with no UI."""
    await _validate_integration_entry(
        FakeAdmissionRequest(resource=_with_entry("example", "/integrations/example/app/entry.js"))
    )
    await _validate_integration_entry(FakeAdmissionRequest(resource=make_integration("example")))


@pytest.mark.parametrize(
    "entry",
    [
        "/integrations/other/app/entry.js",
        "/integrations/example",
        "/app/example/entry.js",
        "https://example.com/integrations/example/entry.js",
        "//example.com/integrations/example/entry.js",
        "/integrations/example/../other/entry.js",
        "/integrations/example/entry.js?next=/api",
    ],
)
async def test_integration_cannot_name_an_entry_outside_its_prefix(entry: str) -> None:
    """Another prefix, another host, and a path that climbs out are refused."""
    with pytest.raises(AdmissionDenied) as raised:
        await _validate_integration_entry(FakeAdmissionRequest(resource=_with_entry("example", entry)))
    assert raised.value.reason == "EntryOutsideIntegration"


async def test_integration_update_that_keeps_its_entry_is_not_checked() -> None:
    """A write that leaves the product info alone passes, so an older Integration can still be deleted."""
    current = _with_entry("example", "/app/example/entry.js")
    await _validate_integration_entry(
        FakeAdmissionRequest(operation="UPDATE", resource=current, old_resource=current.model_copy(deep=True))
    )
