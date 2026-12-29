"""Reference helpers, reconcile handlers, and watch mappers."""

from base64 import b64decode
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock, PropertyMock

import pytest
from cloudcoil.controller import Context, Controller, Request, ResourceKey, TerminalError, Wait, get_condition
from cloudcoil.errors import ResourceConflict
from cloudcoil.models.kubernetes.core.v1 import Secret, Service
from cloudcoil.resources import Resource

from lib_opendefence_core.models.v1alpha1 import (
    API_VERSION,
    INTEGRATIONS_SYNCED_CONDITION,
    PORTS_READY_CONDITION,
    READY_CONDITION,
    REFERENCES_RESOLVED_CONDITION,
    Group,
    GroupSync,
    Integration,
    Invite,
    ObjectRef,
    Role,
    RoleSync,
    User,
    UserSync,
)
from lib_opendefence_core.models.v1alpha1.integration import (
    IntegrationHttpRoute,
    IntegrationOidc,
    IntegrationPort,
)
from opendefence_core import oidc
from opendefence_core.k8s_controller.config import get_controller_config
from opendefence_core.k8s_controller.controllers import groups, integrations, invites, roles, users
from opendefence_core.k8s_controller.controllers._refs import referrers_of, resolve_refs
from opendefence_core.k8s_controller.controllers._routes import IngressRoute, Middleware
from opendefence_core.k8s_controller.controllers.groups import (
    group_sync_changed,
    manager_changed,
    parent_group_changed,
    reconcile_group,
)
from opendefence_core.k8s_controller.controllers.groups import role_changed as group_role_changed
from opendefence_core.k8s_controller.controllers.integrations import backend_changed, reconcile_integration
from opendefence_core.k8s_controller.controllers.invites import group_changed as invite_group_changed
from opendefence_core.k8s_controller.controllers.invites import reconcile_invite
from opendefence_core.k8s_controller.controllers.invites import role_changed as invite_role_changed
from opendefence_core.k8s_controller.controllers.roles import reconcile_role, role_sync_changed
from opendefence_core.k8s_controller.controllers.users import group_changed as user_group_changed
from opendefence_core.k8s_controller.controllers.users import reconcile_user, user_sync_changed
from opendefence_core.k8s_controller.controllers.users import role_changed as user_role_changed
from tests.factories import (
    make_group,
    make_integration,
    make_invite,
    make_role,
    make_service,
    make_sync,
    make_user,
    uid,
)
from tests.fakes import FakeCache, FakeClient, FakeContext


async def test_reconcile_user_resolves_refs() -> None:
    """User status receives UIDs for named roles and groups."""
    ctx = FakeContext({Role: FakeCache([make_role("admin")]), Group: FakeCache([make_group("ops")])})
    await reconcile_user(make_user("alice", roles=["admin"], groups=["ops"]), cast(Context[User], ctx))
    assert ctx.status["effective_roles"][0].uid == uid("admin")
    assert ctx.status["effective_groups"][0].uid == uid("ops")
    assert (REFERENCES_RESOLVED_CONDITION, True, "Resolved", "") in ctx.conditions


async def test_reconcile_user_publishes_effective_roles_and_groups() -> None:
    """User status carries ancestor groups and each role once, however many ways the user holds it."""
    ctx = FakeContext(
        {
            Role: FakeCache([make_role("medic"), make_role("comms")]),
            Group: FakeCache(
                [make_group("company", roles=["comms"]), make_group("medics", parent="company", roles=["medic"])]
            ),
        }
    )
    await reconcile_user(make_user("alice", roles=["medic"], groups=["medics"]), cast(Context[User], ctx))
    assert [ref.name for ref in ctx.status["effective_groups"]] == ["medics", "company"]
    assert [ref.name for ref in ctx.status["effective_roles"]] == ["comms", "medic"]


@pytest.mark.parametrize(("roles", "groups"), [(["missing"], []), ([], ["missing"])])
async def test_reconcile_user_waits_for_missing_ref(roles: list[str], groups: list[str]) -> None:
    """Missing direct role and group refs wait instead of failing."""
    ctx = FakeContext()
    with pytest.raises(Wait) as raised:
        await reconcile_user(make_user("alice", roles=roles, groups=groups), cast(Context[User], ctx))
    assert raised.value.reason == "MissingReference"
    assert (REFERENCES_RESOLVED_CONDITION, False, "MissingReference") in [
        (name, status, reason) for name, status, reason, _message in ctx.conditions
    ]


async def test_reconcile_group_and_invite() -> None:
    """Group reports references while Invite validates its references."""
    parent = make_group("root")
    role = make_role("group-admin")
    ctx = FakeContext(
        {Group: FakeCache([parent]), User: FakeCache([make_user("alice")]), Role: FakeCache([role])},
    )
    group = make_group("ops", parent="root", managers=["alice"], roles=["group-admin"])
    await reconcile_group(group, cast(Context[Group], ctx))
    assert ctx.status["effective_parent"].uid == uid("root")
    manager = ctx.cached(User).get("alice")
    assert manager is not None and manager.metadata is not None
    assert ctx.status["effective_managers"][0].uid == manager.metadata.uid
    assert ctx.status["effective_roles"][0].uid == uid("group-admin")

    invite_ctx = FakeContext({Group: FakeCache([parent]), Role: FakeCache([role])})
    invite = make_invite("onboarding", groups=["root"], roles=["group-admin"])
    await reconcile_invite(invite, cast(Context[Invite], invite_ctx))
    assert set(invite_ctx.status) == {"observed_generation"}
    assert invite_ctx.conditions[-2] == (REFERENCES_RESOLVED_CONDITION, True, "Resolved", "")


async def test_reconcile_group_rejects_self_parent() -> None:
    """A group may not name itself as parent."""
    ctx = FakeContext()
    with pytest.raises(TerminalError):
        await reconcile_group(make_group("ops", parent="ops"), cast(Context[Group], ctx))
    assert ctx.conditions[1][2] == "SelfReference"


async def test_reconcile_group_rejects_parent_cycle() -> None:
    """A two-node parent loop is a permanent reconcile failure."""
    ctx = FakeContext({Group: FakeCache([make_group("eng", parent="ops")])})
    with pytest.raises(TerminalError):
        await reconcile_group(make_group("ops", parent="eng"), cast(Context[Group], ctx))
    assert ctx.conditions[1][2] == "CycleDetected"
    assert "ops -> eng -> ops" in ctx.conditions[1][3]


async def test_reconcile_group_waits_for_missing_ancestor() -> None:
    """A missing ancestor waits instead of resolving the immediate parent."""
    ctx = FakeContext({Group: FakeCache([make_group("eng", parent="missing")])})
    with pytest.raises(Wait) as raised:
        await reconcile_group(make_group("ops", parent="eng"), cast(Context[Group], ctx))
    assert raised.value.reason == "MissingReference"
    assert ctx.conditions[1][2] == "MissingReference"


async def test_reconcile_integration_syncs_integration_roles() -> None:
    """Integration roles are created, dropped owned Roles are deleted, and other Roles stay."""
    owned = make_role("old-role", owner="tak")
    other = make_role("admin")
    client = FakeClient([owned, other])
    ctx = FakeContext({Role: FakeCache([owned, other])}, {Role: client})
    await reconcile_integration(make_integration("tak", roles=["mission-lead"]), cast(Context[Integration], ctx))
    assert [role.name for role in ctx.ensured] == ["mission-lead"]
    assert cast(Role, ctx.ensured[0]).spec.display_name == "mission-lead"
    assert client.deleted == [(None, "old-role")]
    assert ctx.conditions[-2][:3] == (REFERENCES_RESOLVED_CONDITION, True, "Resolved")


async def test_reconcile_integration_writes_routes() -> None:
    """Each domain with routes gets one IngressRoute in the Integration's namespace."""
    integration = make_integration("matrix")
    integration.spec.network.ingress.http_routes = [
        IntegrationHttpRoute(domain="Public", path="/_matrix", service="matrix-synapse", port=8008),
        IntegrationHttpRoute(domain="Public", path="/integrations/matrix/", service="matrix-web", port=8080),
        IntegrationHttpRoute(domain="App", path="/integrations/matrix/ui", service="matrix-ui", port=8080),
    ]
    ctx = FakeContext()
    await reconcile_integration(integration, cast(Context[Integration], ctx))
    public, app = ctx.ensured
    shared = [
        {"name": "strip-identity-headers", "namespace": "traefik-system"},
        {"name": "hsts", "namespace": "traefik-system"},
    ]
    assert (public.kind, public.name, public.namespace) == ("IngressRoute", "matrix-public", "matrix")
    assert cast(Any, public)["spec"] == {
        "entryPoints": ["websecure"],
        "routes": [
            {
                "kind": "Rule",
                "match": "Host(`local-dev.opendefence.fi`) && (Path(`/_matrix`) || PathPrefix(`/_matrix/`))",
                "middlewares": shared,
                "services": [{"name": "matrix-synapse", "port": 8008}],
            },
            {
                "kind": "Rule",
                "match": "Host(`local-dev.opendefence.fi`) && PathPrefix(`/integrations/matrix/`)",
                "middlewares": shared,
                "services": [{"name": "matrix-web", "port": 8080}],
            },
        ],
        "tls": {},
    }
    assert (app.name, app.namespace) == ("matrix-app", "matrix")
    assert cast(Any, app)["spec"] == {
        "entryPoints": ["websecure"],
        "routes": [
            {
                "kind": "Rule",
                "match": "Host(`app.local-dev.opendefence.fi`) && "
                "(Path(`/integrations/matrix/ui`) || PathPrefix(`/integrations/matrix/ui/`))",
                "middlewares": [shared[0], {"name": "pass-client-cert", "namespace": "traefik-system"}, shared[1]],
                "services": [{"name": "matrix-ui", "port": 8080}],
            },
        ],
        "tls": {"options": {"name": "core-mtls", "namespace": "traefik-system"}},
    }


async def test_reconcile_integration_strips_route_prefixes() -> None:
    """Each stripPrefix gets its own Middleware, written before the route whose rule ends with it."""
    integration = make_integration("matrix")
    integration.spec.network.ingress.http_routes = [
        IntegrationHttpRoute(
            domain="Public",
            path="/integrations/matrix/api",
            strip_prefix="/integrations/matrix/api",
            service="api",
            port=9000,
        ),
        IntegrationHttpRoute(
            domain="Public",
            path="/integrations/matrix/workload",
            strip_prefix="/integrations/matrix/workload",
            service="workload",
            port=8080,
        ),
    ]
    ctx = FakeContext()
    await reconcile_integration(integration, cast(Context[Integration], ctx))
    strip_api, strip_workload, public = ctx.ensured
    assert (strip_api.kind, strip_api.namespace) == ("Middleware", "matrix")
    assert cast(Any, strip_api)["spec"] == {"stripPrefix": {"prefixes": ["/integrations/matrix/api"]}}
    assert cast(Any, strip_workload)["spec"] == {"stripPrefix": {"prefixes": ["/integrations/matrix/workload"]}}
    assert strip_api.name != strip_workload.name
    last = [rule["middlewares"][-1] for rule in cast(Any, public)["spec"]["routes"]]
    assert last == [{"name": strip_api.name}, {"name": strip_workload.name}]


async def test_reconcile_integration_keeps_a_regex_route_below_its_plain_path() -> None:
    """A regex path is matched together with its leading plain segments."""
    integration = make_integration("matrix")
    integration.spec.network.ingress.http_routes = [
        IntegrationHttpRoute(domain="Public", path="^/_workload/(v1|v2)/(start|stop)$", service="workload", port=8080),
    ]
    ctx = FakeContext()
    await reconcile_integration(integration, cast(Context[Integration], ctx))
    assert cast(Any, ctx.ensured[0])["spec"]["routes"][0]["match"] == (
        "Host(`local-dev.opendefence.fi`) && (Path(`/_workload`) || PathPrefix(`/_workload/`))"
        " && PathRegexp(`^/_workload/(v1|v2)/(start|stop)$`)"
    )


async def test_reconcile_integration_denies_blocked_paths() -> None:
    """A blocked path gets its own rule with the deny middleware and a priority above every route."""
    integration = make_integration("matrix")
    integration.spec.network.ingress.http_routes = [
        IntegrationHttpRoute(
            domain="Public",
            path="/integrations/matrix/workload",
            blocked_paths=["/integrations/matrix/workload/admin"],
            service="workload",
            port=8080,
        ),
    ]
    ctx = FakeContext()
    await reconcile_integration(integration, cast(Context[Integration], ctx))
    served, blocked = cast(Any, ctx.ensured[0])["spec"]["routes"]
    assert "priority" not in served
    assert blocked == {
        "kind": "Rule",
        "match": "Host(`local-dev.opendefence.fi`) && "
        "(Path(`/integrations/matrix/workload/admin`) || PathPrefix(`/integrations/matrix/workload/admin/`))",
        "priority": 10000,
        "middlewares": [{"name": "deny", "namespace": "traefik-system"}],
        "services": [{"name": "workload", "port": 8080}],
    }


async def test_reconcile_integration_deletes_dropped_routes() -> None:
    """Owned routes and strip Middlewares that the spec no longer needs are deleted; other objects stay."""

    def traefik(kind: type[Resource], name: str, owner: str) -> Resource:
        """Traefik object in the matrix namespace, owned by the named Integration."""
        owner_reference = {
            "apiVersion": API_VERSION,
            "kind": "Integration",
            "name": owner,
            "uid": uid(owner),
            "controller": True,
        }
        return kind.model_validate(
            {"metadata": {"name": name, "namespace": "matrix", "uid": uid(name), "ownerReferences": [owner_reference]}}
        )

    integration = make_integration("matrix")
    integration.spec.network.ingress.http_routes = [
        IntegrationHttpRoute(domain="Public", path="/integrations/matrix/workload", service="workload", port=8080),
    ]
    routes = [
        traefik(IngressRoute, "matrix-public", "matrix"),
        traefik(IngressRoute, "matrix-app", "matrix"),
        traefik(IngressRoute, "other-app", "other"),
    ]
    strips = [traefik(Middleware, "matrix-strip-00000000", "matrix")]
    clients: dict[type[Resource], FakeClient[Any]] = {IngressRoute: FakeClient(routes), Middleware: FakeClient(strips)}
    ctx = FakeContext({IngressRoute: FakeCache(routes), Middleware: FakeCache(strips)}, clients)
    await reconcile_integration(integration, cast(Context[Integration], ctx))
    assert clients[IngressRoute].deleted == [("matrix", "matrix-app")]
    assert clients[Middleware].deleted == [("matrix", "matrix-strip-00000000")]


async def test_integration_does_not_delete_replaced_role() -> None:
    """A stale cache cannot delete a new Role owned by another Integration."""
    cached = make_role("old-role", owner="tak")
    replacement = make_role("old-role", owner="radio")
    assert replacement.metadata is not None
    replacement.metadata.uid = "replacement-uid"
    client = FakeClient([replacement])
    ctx = FakeContext({Role: FakeCache([cached])}, clients={Role: client})
    with pytest.raises(ResourceConflict):
        await reconcile_integration(make_integration("tak"), cast(Context[Integration], ctx))
    assert client.deleted == []


async def test_reconcile_role_marks_resolved() -> None:
    """Roles have no outgoing refs and report ReferencesResolved."""
    ctx = FakeContext()
    await reconcile_role(make_role("admin"), cast(Context[Role], ctx))
    assert ctx.conditions[-2] == (REFERENCES_RESOLVED_CONDITION, True, "Resolved", "")


async def test_reconcile_reports_the_observed_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cloudcoil records the generation it reconciled and Ready; the API reads a stale generation as pending."""
    monkeypatch.setattr(Context, "cached", Mock(return_value=FakeCache()))  # No informers run in tests
    role = make_role("admin")
    assert role.metadata is not None
    role.metadata.generation = 3
    await roles.reconcile(Request(ResourceKey("admin"), role))
    assert role.status is not None
    assert role.status.observed_generation == 3
    ready = get_condition(role, READY_CONDITION)
    assert ready is not None
    assert ready.status == "True"


async def test_reconcile_that_waits_is_not_ready() -> None:
    """A wait records the generation and its reason, so the conditions of an earlier reconcile do not read as current."""
    ctx = FakeContext()
    invite = make_invite("onboarding", groups=["missing"])
    assert invite.metadata is not None
    invite.metadata.generation = 2
    with pytest.raises(Wait):
        await reconcile_invite(invite, cast(Context[Invite], ctx))
    assert ctx.status == {"observed_generation": 2}
    assert ctx.conditions[-1][:3] == (READY_CONDITION, False, "MissingReference")


async def test_reconcile_that_fails_is_not_ready() -> None:
    """An error leaves the conditions of the last good reconcile in place; Ready tells the API not to trust them."""
    ctx = FakeContext({Group: FakeCache([make_group("eng", parent="ops")])})
    with pytest.raises(TerminalError):
        await reconcile_group(make_group("ops", parent="eng"), cast(Context[Group], ctx))
    assert ctx.conditions[-1] == (READY_CONDITION, False, "ReconcileFailed", "")


async def test_reconcile_group_publishes_effective_fields_from_the_tree() -> None:
    """Group status carries the ancestors, and the roles and managers of the group and of each ancestor."""
    ctx = FakeContext(
        {
            Group: FakeCache(
                [
                    make_group("ops", roles=["ops-role"], managers=["olga"]),
                    make_group("alpha", parent="ops", roles=["alpha-role", "ops-role"], managers=["alma"]),
                ]
            ),
            User: FakeCache([make_user("olga"), make_user("alma"), make_user("tim")]),
            Role: FakeCache([make_role("ops-role"), make_role("alpha-role"), make_role("team-role")]),
        }
    )
    team = make_group("team", parent="alpha", roles=["team-role"], managers=["tim"])
    await reconcile_group(team, cast(Context[Group], ctx))
    assert [ref.name for ref in ctx.status["effective_groups"]] == ["alpha", "ops"]
    assert ctx.status["effective_parent"].name == "alpha"
    assert {ref.name for ref in ctx.status["effective_roles"]} == {"team-role", "alpha-role", "ops-role"}
    assert len(ctx.status["effective_roles"]) == 3
    assert {ref.name for ref in ctx.status["effective_managers"]} == {"tim", "alma", "olga"}


def test_group_change_requeues_every_group_below(monkeypatch: pytest.MonkeyPatch) -> None:
    """A change to a Group requeues its children and grandchildren, but not other Groups."""
    cache = FakeCache(
        [
            make_group("ops"),
            make_group("alpha", parent="ops"),
            make_group("team", parent="alpha"),
            make_group("other"),
        ]
    )
    monkeypatch.setattr(Controller, "ready", PropertyMock(return_value=True))
    monkeypatch.setattr(groups, "cached", Mock(return_value=cache))
    assert sorted(key.name for key in parent_group_changed(make_group("ops"))) == ["alpha", "team"]


def test_referrers_of_matches_name_refs() -> None:
    """Reverse mapping finds objects that name the target."""
    alice = make_user("alice", roles=["admin"])
    bob = make_user("bob", roles=["group-admin"])
    keys = referrers_of([alice, bob], lambda user: user.spec.assigned_roles, make_role("admin"))
    assert keys == [ResourceKey("alice")]


@pytest.mark.parametrize(
    ("controller", "mapper", "primary", "target"),
    [
        (groups, parent_group_changed, make_group("dependent", parent="target"), make_group("target")),
        (groups, manager_changed, make_group("dependent", managers=["target"]), make_user("target")),
        (groups, group_role_changed, make_group("dependent", roles=["target"]), make_role("target")),
        (invites, invite_group_changed, make_invite("dependent", groups=["target"]), make_group("target")),
        (invites, invite_role_changed, make_invite("dependent", roles=["target"]), make_role("target")),
    ],
)
def test_watch_mappers_wait_for_initial_sync(
    monkeypatch: pytest.MonkeyPatch,
    controller: Controller[Any],
    mapper: Callable[[Any], list[ResourceKey]],
    primary: Resource,
    target: Resource,
) -> None:
    """Initial list events must not read unsynced snapshots; later events requeue dependents."""
    ready = PropertyMock(return_value=False)
    monkeypatch.setattr(Controller, "ready", ready)
    cache = Mock()
    cache.list.return_value = [primary]
    cached = Mock(return_value=cache)
    monkeypatch.setattr(controller, "cached", cached)

    assert mapper(target) == []
    cached.assert_not_called()

    ready.return_value = True
    assert mapper(target) == [ResourceKey("dependent")]
    cached.assert_called_once_with(type(primary))

    cache.list.side_effect = RuntimeError("Informer watch failed")
    with pytest.raises(RuntimeError, match="Informer watch failed"):
        mapper(target)


def test_user_mappers_requeue_effective_holders(monkeypatch: pytest.MonkeyPatch) -> None:
    """A change to an ancestor group or a group-granted role requeues the users below it, once caches are synced."""
    company = make_group("company", roles=["comms"])
    caches: dict[type[Resource], FakeCache[Any]] = {
        User: FakeCache(
            [
                make_user("member", groups=["medics"]),
                make_user("direct", roles=["comms"]),
                make_user("early", groups=["late"]),
                make_user("other", groups=["staff"]),
            ]
        ),
        Group: FakeCache([company, make_group("medics", parent="company"), make_group("staff")]),
    }
    ready = PropertyMock(return_value=False)
    monkeypatch.setattr(Controller, "ready", ready)
    cached = Mock(side_effect=caches.__getitem__)
    monkeypatch.setattr(users, "cached", cached)

    assert user_group_changed(company) == []
    assert user_role_changed(make_role("comms")) == []
    cached.assert_not_called()

    ready.return_value = True
    assert user_group_changed(company) == [ResourceKey("member")]
    assert user_role_changed(make_role("comms")) == [ResourceKey("member"), ResourceKey("direct")]
    assert user_group_changed(make_group("late")) == [ResourceKey("early")]


def test_resolve_refs_skips_objects_without_uid() -> None:
    """A cached object without a UID is treated as missing."""
    role = make_role("admin")
    assert role.metadata is not None
    role.metadata.uid = None
    ctx = FakeContext({Role: FakeCache([role])})
    with pytest.raises(Wait):
        resolve_refs(ctx, Role, [ObjectRef(name="admin")])


@pytest.mark.parametrize(
    "case",
    [
        pytest.param((UserSync, make_user, reconcile_user), id="UserSync"),
        pytest.param((GroupSync, make_group, reconcile_group), id="GroupSync"),
        pytest.param((RoleSync, make_role, reconcile_role), id="RoleSync"),
    ],
)
@pytest.mark.parametrize(
    ("synced", "synced_generation", "expected", "condition"),
    [
        pytest.param(None, None, None, (True, "NoSyncs", ""), id="no-sync"),
        pytest.param(None, None, ("Pending", ""), (False, "Pending", "Not synced: tak/alpha"), id="no-condition"),
        pytest.param(True, 2, ("Synced", ""), (True, "Synced", ""), id="current"),
        pytest.param(
            True, 1, ("Pending", "Synced generation 1"), (False, "Pending", "Not synced: tak/alpha"), id="older"
        ),
        pytest.param(
            True, 3, ("Pending", "Synced generation 3"), (False, "Pending", "Not synced: tak/alpha"), id="newer"
        ),
        pytest.param(
            False,
            2,
            ("Failed", "Unreachable: TAK server is down"),
            (False, "Failed", "Not synced: tak/alpha"),
            id="failed",
        ),
    ],
)
async def test_reconcile_reports_the_sync_state(
    case: tuple[type[UserSync | GroupSync | RoleSync], Callable[[str], User | Group | Role], Callable[..., Any]],
    synced: bool | None,
    synced_generation: int | None,
    expected: tuple[str, str] | None,
    condition: tuple[bool, str, str],
) -> None:
    """Each User, Group, and Role lists its Syncs in status.syncs and sums them up in IntegrationsSynced.

    No Sync is no error. A syncedGeneration newer than the generation, as after a restore, is Pending too.
    """
    kind, make, reconcile = case
    resource = make("alpha")
    assert resource.metadata is not None
    resource.metadata.generation = 2
    syncs = [make_sync(kind, "bravo", synced=True, synced_generation=2)]  # Names another resource
    if expected is not None:
        syncs.append(make_sync(kind, "alpha", synced=synced, synced_generation=synced_generation))
    ctx = FakeContext({kind: FakeCache(syncs)})
    await reconcile(resource, ctx)
    observed = [(item.namespace, item.name, item.state, item.message) for item in ctx.status["syncs"]]
    assert observed == ([] if expected is None else [("tak", "alpha", *expected)])
    assert (INTEGRATIONS_SYNCED_CONDITION, *condition) in ctx.conditions


async def test_a_failed_sync_outranks_a_pending_sync() -> None:
    """IntegrationsSynced says Failed when one Sync failed, and names each Sync that is not synced."""
    syncs = [
        make_sync(UserSync, "alpha", synced=None, synced_generation=None, namespace="radio"),
        make_sync(UserSync, "alpha", synced=False, synced_generation=1, namespace="mumble"),
    ]
    ctx = FakeContext({UserSync: FakeCache(syncs)})
    await reconcile_user(make_user("alpha"), cast(Context[User], ctx))
    assert [item.namespace for item in ctx.status["syncs"]] == ["mumble", "radio"]
    assert (INTEGRATIONS_SYNCED_CONDITION, False, "Failed", "Not synced: mumble/alpha, radio/alpha") in ctx.conditions


@pytest.mark.parametrize(
    ("controller", "mapper", "kind", "target"),
    [
        (users, user_sync_changed, UserSync, User),
        (groups, group_sync_changed, GroupSync, Group),
        (roles, role_sync_changed, RoleSync, Role),
    ],
)
def test_sync_changed_requeues_the_named_resource(
    monkeypatch: pytest.MonkeyPatch,
    controller: Controller[Any],
    mapper: Callable[[Any], list[ResourceKey]],
    kind: type[UserSync | GroupSync | RoleSync],
    target: type[User | Group | Role],
) -> None:
    """A Sync event requeues the resource it names; a Sync that names a missing resource requeues nothing."""
    ready = PropertyMock(return_value=False)
    monkeypatch.setattr(Controller, "ready", ready)
    caches = {
        User: FakeCache([make_user("alpha")]),
        Group: FakeCache([make_group("alpha")]),
        Role: FakeCache([make_role("alpha")]),
    }
    cached = Mock(side_effect=caches.__getitem__)
    monkeypatch.setattr(controller, "cached", cached)
    sync = make_sync(kind, "alpha", synced=True, synced_generation=1)
    assert mapper(sync) == []

    ready.return_value = True
    assert mapper(sync) == [ResourceKey("alpha")]
    cached.assert_called_with(target)
    assert mapper(make_sync(kind, "ghost", synced=True, synced_generation=1)) == []


@pytest.mark.parametrize("service_type", ["LoadBalancer", "NodePort"])
async def test_reconcile_integration_opens_ports(monkeypatch: pytest.MonkeyPatch, service_type: str) -> None:
    """One <service>-external Service carries every port of a backend. A dropped one is deleted."""
    monkeypatch.setattr(get_controller_config(), "port_service_type", service_type)
    integration = make_integration("radio")
    integration.spec.network.ingress.ports = [
        IntegrationPort(name="feed", protocol="UDP", public_port=5000, service="relay", port=4000),
        IntegrationPort(name="control", protocol="TCP", public_port=5001, service="relay", port=4001),
    ]
    backend = make_service("relay", "radio", ports=[(4000, "UDP", "feed"), (4001, "TCP", 8001)])
    dropped = make_service("old-external", "radio", owner="radio")
    client = FakeClient([backend, dropped])
    ctx = FakeContext({Service: FakeCache([backend, dropped])}, {Service: client})
    await reconcile_integration(integration, cast(Context[Integration], ctx))
    [service] = [item for item in ctx.ensured if isinstance(item, Service)]
    assert (service.name, service.namespace) == ("relay-external", "radio")
    node = service_type == "NodePort"
    assert service.model_dump(mode="json", by_alias=True, exclude_none=True)["spec"] == {
        "type": service_type,
        **({} if node else {"allocateLoadBalancerNodePorts": False}),
        "selector": {"app": "relay"},
        "ports": [
            {"name": "udp-5000", "protocol": "UDP", "port": 5000, "targetPort": "feed"}
            | ({"nodePort": 5000} if node else {}),
            {"name": "tcp-5001", "protocol": "TCP", "port": 5001, "targetPort": 8001}
            | ({"nodePort": 5001} if node else {}),
        ],
    }
    assert client.deleted == [("radio", "old-external")]
    assert (PORTS_READY_CONDITION, True, "Opened", "") in ctx.conditions


async def test_reconcile_integration_opens_a_port_range() -> None:
    """Each port of a range goes to the backend port that is the same distance above port."""
    integration = make_integration("radio")
    integration.spec.network.ingress.ports = [
        IntegrationPort(
            name="media", protocol="UDP", public_port=5000, public_port_end=5002, service="relay", port=4000
        )
    ]
    backend = make_service("relay", "radio", ports=[(4000, "UDP", 4000), (4001, "UDP", 4001), (4002, "UDP", "last")])
    ctx = FakeContext({Service: FakeCache([backend])})
    await reconcile_integration(integration, cast(Context[Integration], ctx))
    [service] = [item for item in ctx.ensured if isinstance(item, Service)]
    assert service.spec is not None
    opened = [
        (port.name, port.port, port.target_port.root if port.target_port else None) for port in service.spec.ports or []
    ]
    assert opened == [
        ("udp-5000", 5000, 4000),
        ("udp-5001", 5001, 4001),
        ("udp-5002", 5002, "last"),
    ]


async def test_reconcile_integration_waits_for_each_backend_port_of_a_range() -> None:
    """A range with a backend port missing opens no port, and is reported."""
    integration = make_integration("radio")
    integration.spec.network.ingress.ports = [
        IntegrationPort(
            name="media", protocol="UDP", public_port=5000, public_port_end=5001, service="relay", port=4000
        )
    ]
    backend = make_service("relay", "radio", ports=[(4000, "UDP", 4000)])
    ctx = FakeContext({Service: FakeCache([backend])})
    with pytest.raises(Wait):
        await reconcile_integration(integration, cast(Context[Integration], ctx))
    assert ctx.conditions[-2][:3] == (PORTS_READY_CONDITION, False, "BackendNotFound")
    assert ctx.ensured == []


async def test_reconcile_integration_waits_for_a_port_backend() -> None:
    """A port with no backend Service is reported."""
    integration = make_integration("radio")
    integration.spec.network.ingress.ports = [
        IntegrationPort(name="feed", protocol="UDP", public_port=5000, service="relay", port=4000)
    ]
    ctx = FakeContext()
    with pytest.raises(Wait):
        await reconcile_integration(integration, cast(Context[Integration], ctx))
    assert ctx.conditions[-2][:3] == (PORTS_READY_CONDITION, False, "BackendNotFound")
    assert ctx.ensured == []


async def test_reconcile_integration_writes_the_oidc_secret(oidc_client_key: Path) -> None:
    """An OIDC client gets a Secret in its namespace, also while a port waits for its backend."""
    _ = oidc_client_key
    integration = make_integration("tak")
    client = {"secretName": "tak-oidc", "redirectUris": [{"domain": "App", "path": "/cb"}]}  # pragma: allowlist secret
    integration.spec.oidc = IntegrationOidc.model_validate(client)
    integration.spec.network.ingress.ports = [
        IntegrationPort(name="feed", protocol="UDP", public_port=5000, service="relay", port=4000)
    ]
    ctx = FakeContext()
    with pytest.raises(Wait):
        await reconcile_integration(integration, cast(Context[Integration], ctx))
    [secret] = ctx.ensured
    assert isinstance(secret, Secret)
    assert (secret.namespace, secret.name) == ("tak", "tak-oidc")
    assert {key: b64decode(value).decode() for key, value in (secret.data or {}).items()} == {
        "issuer": "https://local-dev.opendefence.fi/api/v3/oidc",
        "clientId": "tak",
        "clientSecret": oidc.client_secret("tak"),
    }


def test_backend_changed_requeues_the_integration(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Service that a port names requeues the Integration of its namespace, once caches are synced."""
    ready = PropertyMock(return_value=False)
    monkeypatch.setattr(Controller, "ready", ready)
    integration = make_integration("radio")
    integration.spec.network.ingress.ports = [
        IntegrationPort(name="feed", protocol="UDP", public_port=5000, service="relay", port=4000)
    ]
    monkeypatch.setattr(integrations, "cached", Mock(return_value=FakeCache([integration])))
    assert backend_changed(make_service("relay", "radio")) == []

    ready.return_value = True
    assert backend_changed(make_service("relay", "radio")) == [ResourceKey("radio")]
    assert backend_changed(make_service("other", "radio")) == []
    assert backend_changed(make_service("relay", "elsewhere")) == []
