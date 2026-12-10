"""Group endpoints, with Kubernetes access replaced by fakes."""

from collections.abc import Iterable, Iterator

import pytest
from cloudcoil.errors import APIError, ResourceConflict
from fastapi.testclient import TestClient

from lib_opendefence_core.models.v1alpha1 import Group, Role, User
from opendefence_core.api.app import app
from opendefence_core.api.dependencies import mtls_user
from opendefence_core.api.lib.uids import compact
from tests.factories import make_group, make_role, make_user, uid
from tests.fakes import FakeList

client = TestClient(app)


def object_id(name: str) -> str:
    """REST id of the object the factories build under this name."""
    return compact(uid(name))


def role_ref(name: str) -> dict[str, str]:
    """RoleRef body for the role the factories build under this name."""
    return {"id": object_id(name), "name": name, "displayName": name}


def user_summary(name: str, callsign: str, state: str = "pending") -> dict[str, str]:
    """UserSummary body for the user the factories build under this name."""
    return {"id": object_id(name), "callsign": callsign, "state": state}


@pytest.fixture
def groups(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Group]]:
    """A root group with one child, and two users, one of them a member of the child.

    Requests are signed in as user-1, who holds the admin role.
    """
    store = [make_group("battalion"), make_group("squad", parent="battalion", roles=["medic"])]
    users = [
        make_user("user-1", callsign="alpha1", groups=["squad"], effective_roles=["admin"]),
        make_user("user-2", callsign="bravo2"),
    ]

    async def async_list(cls: type[Group], **kwargs: object) -> FakeList[Group]:
        _ = cls, kwargs
        return FakeList(store)

    async def async_create(self: Group, dry_run: bool = False) -> Group:
        _ = dry_run
        if any(found.name == self.name for found in store):
            raise ResourceConflict(f"groups {self.name} already exists", status_code=409)
        if self.metadata is not None:
            self.metadata.uid = uid(self.name or "")  # The API server assigns the uid
        store.append(self)
        return self

    async def async_update(self: Group, dry_run: bool = False) -> Group:
        _ = dry_run
        return self

    async def async_remove(self: Group, **kwargs: object) -> Group:
        _ = kwargs
        store.remove(self)
        return self

    async def user_list(cls: type[User], **kwargs: object) -> FakeList[User]:
        _ = cls, kwargs
        return FakeList(users)

    async def user_update(self: User, dry_run: bool = False) -> User:
        _ = dry_run
        return self

    async def role_list(cls: type[Role], **kwargs: object) -> FakeList[Role]:
        _ = cls, kwargs
        return FakeList([make_role(name) for name in ("medic", "sniper")])

    monkeypatch.setattr(Role, "async_list", classmethod(role_list))
    monkeypatch.setattr(Group, "async_list", classmethod(async_list))
    monkeypatch.setattr(Group, "async_create", async_create)
    monkeypatch.setattr(Group, "async_update", async_update)
    monkeypatch.setattr(Group, "async_remove", async_remove)
    monkeypatch.setattr(User, "async_list", classmethod(user_list))
    monkeypatch.setattr(User, "async_update", user_update)
    app.dependency_overrides[mtls_user] = lambda: users[0]
    yield store
    app.dependency_overrides.clear()


def test_groups_need_a_token() -> None:
    """The endpoints are authenticated."""
    assert client.get("/api/v3/groups").status_code == 401


def test_read_groups(groups: list[Group]) -> None:
    """Listing names the parent by id and carries the granted roles."""
    _ = groups
    response = client.get("/api/v3/groups")
    assert response.status_code == 200
    assert [(group["id"], group["name"], group["parentId"], group["roles"]) for group in response.json()] == [
        (object_id("battalion"), "battalion", None, []),
        (object_id("squad"), "squad", object_id("battalion"), [role_ref("medic")]),
    ]


def test_create_and_read_group(groups: list[Group]) -> None:
    """A created group is readable by id, under the parent named by id."""
    _ = groups
    created = client.post(
        "/api/v3/groups",
        json={"name": "platoon", "displayName": "Platoon", "parentId": object_id("battalion")},
    )
    assert created.status_code == 201
    assert client.get(f"/api/v3/groups/{object_id('platoon')}").json() == {
        "id": object_id("platoon"),
        "name": "platoon",
        "displayName": "Platoon",
        "parentId": object_id("battalion"),
        "roles": [],
        "managers": [],
    }


def test_create_group_rejects_an_unknown_parent(groups: list[Group]) -> None:
    """A parent id no group holds is 404."""
    _ = groups
    response = client.post(
        "/api/v3/groups",
        json={"name": "platoon", "displayName": "Platoon", "parentId": object_id("nobody")},
    )
    assert response.status_code == 404


def test_create_duplicate_group(groups: list[Group]) -> None:
    """A name another group holds is 409."""
    _ = groups
    assert client.post("/api/v3/groups", json={"name": "squad", "displayName": "Squad"}).status_code == 409


def test_create_group_rejects_bad_name(groups: list[Group]) -> None:
    """Group names must be Kubernetes resource names."""
    _ = groups
    assert client.post("/api/v3/groups", json={"name": "Not Valid!", "displayName": "X"}).status_code == 422


def test_unknown_group(groups: list[Group]) -> None:
    """An id no group holds is 404, and a bare name is 422."""
    _ = groups
    assert client.get(f"/api/v3/groups/{object_id('missing')}").status_code == 404
    assert client.get("/api/v3/groups/squad").status_code == 422


def test_patch_group_display_name(groups: list[Group]) -> None:
    """Only the sent fields change."""
    _ = groups
    response = client.patch(f"/api/v3/groups/{object_id('squad')}", json={"displayName": "Squad One"})
    assert response.status_code == 200
    assert response.json()["displayName"] == "Squad One"
    assert response.json()["parentId"] == object_id("battalion")


def test_patch_group_clears_the_parent(groups: list[Group]) -> None:
    """Sending a null parent makes the group a root."""
    _ = groups
    response = client.patch(f"/api/v3/groups/{object_id('squad')}", json={"parentId": None})
    assert response.status_code == 200
    assert response.json()["parentId"] is None


def test_patch_group_keeps_the_parent_when_unsent(groups: list[Group]) -> None:
    """Leaving the parent out does not clear it."""
    _ = groups
    patched = client.patch(f"/api/v3/groups/{object_id('squad')}", json={})
    assert patched.json()["parentId"] == object_id("battalion")


def test_delete_group(groups: list[Group]) -> None:
    """A group with no children is deleted."""
    _ = groups
    assert client.delete(f"/api/v3/groups/{object_id('squad')}").status_code == 204
    assert [group.name for group in groups] == ["battalion"]


def test_read_group_members(groups: list[Group]) -> None:
    """Members are the users that name the group directly, summarised by callsign."""
    _ = groups
    response = client.get(f"/api/v3/groups/{object_id('squad')}/members")
    assert [(user["id"], user["callsign"]) for user in response.json()] == [(object_id("user-1"), "alpha1")]


def test_add_and_remove_member(groups: list[Group]) -> None:
    """Membership is stored on the user and both writes are idempotent."""
    _ = groups
    battalion, bravo = object_id("battalion"), object_id("user-2")
    added = client.put(f"/api/v3/groups/{battalion}/members/{bravo}")
    assert added.status_code == 200
    assert client.put(f"/api/v3/groups/{battalion}/members/{bravo}").status_code == 200
    assert [user["id"] for user in client.get(f"/api/v3/groups/{battalion}/members").json()] == [bravo]
    assert client.delete(f"/api/v3/groups/{battalion}/members/{bravo}").status_code == 204
    assert client.delete(f"/api/v3/groups/{battalion}/members/{bravo}").status_code == 204
    assert client.get(f"/api/v3/groups/{battalion}/members").json() == []


def test_grant_and_revoke_group_role(groups: list[Group]) -> None:
    """A group grants a role, and both writes are idempotent."""
    _ = groups
    battalion, medic = object_id("battalion"), object_id("medic")
    granted = client.put(f"/api/v3/groups/{battalion}/roles/{medic}")
    assert granted.status_code == 200
    assert granted.json()["roles"] == [role_ref("medic")]
    assert client.put(f"/api/v3/groups/{battalion}/roles/{medic}").json()["roles"] == [role_ref("medic")]
    assert client.delete(f"/api/v3/groups/{battalion}/roles/{medic}").status_code == 204
    assert client.delete(f"/api/v3/groups/{battalion}/roles/{medic}").status_code == 204
    assert client.get(f"/api/v3/groups/{battalion}").json()["roles"] == []


def test_grant_unknown_role(groups: list[Group]) -> None:
    """A role that does not exist is 404."""
    _ = groups
    assert client.put(f"/api/v3/groups/{object_id('battalion')}/roles/{object_id('missing')}").status_code == 404


def test_add_and_remove_manager(groups: list[Group]) -> None:
    """Managers are recorded on the group, and both writes are idempotent."""
    _ = groups
    squad, bravo = object_id("squad"), object_id("user-2")
    added = client.put(f"/api/v3/groups/{squad}/managers/{bravo}")
    assert added.status_code == 200
    assert added.json()["managers"] == [user_summary("user-2", "bravo2")]
    again = client.put(f"/api/v3/groups/{squad}/managers/{bravo}")
    assert again.json()["managers"] == [user_summary("user-2", "bravo2")]
    assert client.delete(f"/api/v3/groups/{squad}/managers/{bravo}").status_code == 204
    assert client.delete(f"/api/v3/groups/{squad}/managers/{bravo}").status_code == 204
    assert client.get(f"/api/v3/groups/{squad}").json()["managers"] == []


def test_manager_must_be_a_user(groups: list[Group]) -> None:
    """An unknown user cannot manage a group."""
    _ = groups
    assert client.put(f"/api/v3/groups/{object_id('squad')}/managers/{object_id('user-99')}").status_code == 404


def test_admission_denial_is_a_conflict(groups: list[Group], monkeypatch: pytest.MonkeyPatch) -> None:
    """The controller rejecting a parent cycle is a conflict, not a 500."""
    _ = groups

    async def denied(self: Group, dry_run: bool = False) -> Group:
        _ = self, dry_run
        raise APIError({"message": "Group cycle"}, status_code=403)

    monkeypatch.setattr(Group, "async_update", denied)
    squad = object_id("squad")
    response = client.patch(f"/api/v3/groups/{squad}", json={"parentId": squad})
    assert response.status_code == 409
    assert "cycle" in response.json()["detail"]


def test_member_endpoints_need_both_objects(groups: list[Group]) -> None:
    """An unknown group or user is 404."""
    _ = groups
    assert client.put(f"/api/v3/groups/{object_id('missing')}/members/{object_id('user-2')}").status_code == 404
    assert client.put(f"/api/v3/groups/{object_id('squad')}/members/{object_id('user-99')}").status_code == 404


def sign_in(name: str, roles: Iterable[str] = ()) -> None:
    """Make the next requests come from a user with these effective roles."""
    user = make_user(name, effective_roles=roles)
    app.dependency_overrides[mtls_user] = lambda: user


@pytest.fixture
def tree(groups: list[Group]) -> list[Group]:
    """Adds ops, managed by manager-ops, with the child alpha, managed by manager-alpha.

    The API reads the managers from the specs: the status holds none.
    """
    groups += [
        make_group("ops", managers=["manager-ops"]),
        make_group("alpha", parent="ops", managers=["manager-alpha"]),
    ]
    return groups


def member_url(group: str, user: str = "user-2") -> str:
    """Membership URL of the user in the group."""
    return f"/api/v3/groups/{object_id(group)}/members/{object_id(user)}"


def test_admin_lists_no_groups(groups: list[Group]) -> None:
    """An admin may list the groups when there are none."""
    groups.clear()
    assert client.get("/api/v3/groups").json() == []


def test_manager_manages_the_group_and_its_children(tree: list[Group]) -> None:
    """A manager of ops adds and removes members of ops and of its child alpha."""
    _ = tree
    sign_in("manager-ops")
    for group in ("ops", "alpha"):
        assert client.get(f"/api/v3/groups/{object_id(group)}").status_code == 200
        assert client.put(member_url(group)).status_code == 200
        members = client.get(f"/api/v3/groups/{object_id(group)}/members").json()
        assert [user["id"] for user in members] == [object_id("user-2")]
        assert client.delete(member_url(group)).status_code == 204


def test_removed_manager_loses_the_rights_at_once(tree: list[Group]) -> None:
    """The specs decide: a manager that a Group no longer names gets 403 on it and on its children."""
    ops = next(group for group in tree if group.name == "ops")
    ops.spec.assigned_managers = []
    sign_in("manager-ops")
    for group in ("ops", "alpha"):
        assert client.put(member_url(group)).status_code == 403
    assert client.get("/api/v3/groups").status_code == 403


def test_manager_of_a_child_cannot_manage_the_parent(tree: list[Group]) -> None:
    """A manager of alpha gets 403 on ops."""
    _ = tree
    sign_in("manager-alpha")
    assert client.put(member_url("alpha")).status_code == 200
    assert client.put(member_url("ops")).status_code == 403
    assert client.delete(member_url("ops")).status_code == 403
    assert client.get(f"/api/v3/groups/{object_id('ops')}").status_code == 403
    assert client.get(f"/api/v3/groups/{object_id('ops')}/members").status_code == 403


def test_manager_lists_only_the_managed_groups(tree: list[Group]) -> None:
    """A manager sees the groups they manage and no other."""
    _ = tree
    sign_in("manager-ops")
    assert [group["name"] for group in client.get("/api/v3/groups").json()] == ["ops", "alpha"]
    sign_in("manager-alpha")
    assert [group["name"] for group in client.get("/api/v3/groups").json()] == ["alpha"]


def test_manager_is_matched_by_name(tree: list[Group]) -> None:
    """The User name is the identity: a matching name is enough, whatever the uid."""
    _ = tree
    manager = make_user("manager-ops")
    if manager.metadata is not None:
        manager.metadata.uid = uid("restored")
    app.dependency_overrides[mtls_user] = lambda: manager
    assert client.get(f"/api/v3/groups/{object_id('ops')}").status_code == 200


def test_manager_creates_and_deletes_a_child(tree: list[Group]) -> None:
    """A manager of ops creates a child group under ops and deletes it, but not a top-level group."""
    sign_in("manager-ops")
    created = client.post(
        "/api/v3/groups", json={"name": "bravo", "displayName": "Bravo", "parentId": object_id("ops")}
    )
    assert created.status_code == 201
    assert client.delete(f"/api/v3/groups/{object_id('bravo')}").status_code == 204
    assert "bravo" not in [group.name for group in tree]
    assert client.post("/api/v3/groups", json={"name": "top", "displayName": "Top"}).status_code == 403
    assert client.delete(f"/api/v3/groups/{object_id('ops')}").status_code == 403
    parent = {"name": "x", "displayName": "X", "parentId": object_id("battalion")}
    assert client.post("/api/v3/groups", json=parent).status_code == 403


def test_manager_cannot_delete_the_managed_group(tree: list[Group]) -> None:
    """Deleting a group needs a manager of its parent."""
    _ = tree
    sign_in("manager-alpha")
    assert client.delete(f"/api/v3/groups/{object_id('alpha')}").status_code == 403


def test_manager_cannot_change_the_group(tree: list[Group]) -> None:
    """The name, the parent, the roles, and the managers stay with the admin."""
    _ = tree
    sign_in("manager-ops")
    ops = object_id("ops")
    assert client.patch(f"/api/v3/groups/{ops}", json={"displayName": "Ops"}).status_code == 403
    assert client.put(f"/api/v3/groups/{ops}/roles/{object_id('medic')}").status_code == 403
    assert client.delete(f"/api/v3/groups/{ops}/roles/{object_id('medic')}").status_code == 403
    assert client.put(f"/api/v3/groups/{ops}/managers/{object_id('user-2')}").status_code == 403
    assert client.delete(f"/api/v3/groups/{ops}/managers/{object_id('manager-ops')}").status_code == 403


def test_group_admin_manages_every_group(tree: list[Group]) -> None:
    """A group-admin in no group manages each group, top-level groups included, but cannot change roles."""
    sign_in("group-admin-1", roles=["group-admin"])
    assert [group["name"] for group in client.get("/api/v3/groups").json()] == [group.name for group in tree]
    assert client.put(member_url("battalion")).status_code == 200
    assert client.put(member_url("alpha")).status_code == 200
    assert client.post("/api/v3/groups", json={"name": "top", "displayName": "Top"}).status_code == 201
    assert client.delete(f"/api/v3/groups/{object_id('top')}").status_code == 204
    assert client.put(f"/api/v3/groups/{object_id('ops')}/roles/{object_id('medic')}").status_code == 403
    assert client.put(f"/api/v3/groups/{object_id('ops')}/managers/{object_id('user-2')}").status_code == 403


def test_plain_user_is_forbidden(tree: list[Group]) -> None:
    """A user who holds no role and manages no group gets 403 on each route."""
    _ = tree
    sign_in("user-2")
    assert client.get("/api/v3/groups").status_code == 403
    assert client.get(f"/api/v3/groups/{object_id('missing')}").status_code == 403
    assert client.get(f"/api/v3/groups/{object_id('ops')}").status_code == 403
    assert client.put(member_url("ops")).status_code == 403
    assert client.post("/api/v3/groups", json={"name": "top", "displayName": "Top"}).status_code == 403


@pytest.fixture
def privileged(tree: list[Group]) -> list[Group]:
    """Adds, under ops, admins (gives admin) with its child cell, and leads (gives group-admin).

    The status holds no roles: the API reads the Roles from the specs.
    """
    tree += [
        make_group("admins", parent="ops", roles=["admin"]),
        make_group("cell", parent="admins"),
        make_group("leads", parent="ops", roles=["group-admin"]),
    ]
    return tree


PRIVILEGED = ("admins", "cell", "leads")
ONLY_ADMIN = "Only an admin can change a Group that gives admin or group-admin"


@pytest.mark.parametrize("caller", [("manager-ops", ()), ("group-admin-1", ("group-admin",))])
def test_only_admin_changes_members_of_a_privileged_group(
    privileged: list[Group], caller: tuple[str, tuple[str, ...]]
) -> None:
    """A manager or group-admin gets 403 on the members of a Group that gives admin or group-admin, or inherits it."""
    _ = privileged
    sign_in(*caller)
    for group in PRIVILEGED:
        added = client.put(member_url(group))
        assert added.status_code == 403
        assert added.json()["detail"] == ONLY_ADMIN
        assert client.delete(member_url(group, "user-1")).status_code == 403
        assert client.get(f"/api/v3/groups/{object_id(group)}/members").status_code == 200
    assert client.put(member_url("ops")).status_code == 200


@pytest.mark.parametrize("caller", [("manager-ops", ()), ("group-admin-1", ("group-admin",))])
def test_only_admin_deletes_a_privileged_group(privileged: list[Group], caller: tuple[str, tuple[str, ...]]) -> None:
    """A manager or group-admin cannot delete a Group that inherits admin."""
    sign_in(*caller)
    deleted = client.delete(f"/api/v3/groups/{object_id('cell')}")
    assert deleted.status_code == 403
    assert deleted.json()["detail"] == ONLY_ADMIN
    assert "cell" in [group.name for group in privileged]


def test_admin_changes_a_privileged_group(privileged: list[Group]) -> None:
    """An admin adds and removes members of a privileged Group and deletes it."""
    sign_in("admin-1", roles=["admin"])
    for group in PRIVILEGED:
        assert client.put(member_url(group)).status_code == 200
        assert client.delete(member_url(group)).status_code == 204
    assert client.delete(f"/api/v3/groups/{object_id('cell')}").status_code == 204
    assert "cell" not in [group.name for group in privileged]
