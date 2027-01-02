"""User endpoints, with Kubernetes access replaced by fakes."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from lib_opendefence_core.models.v1alpha1 import Group, Role, User
from opendefence_core.api.app import app
from opendefence_core.api.dependencies import admin_user, mtls_user
from opendefence_core.api.lib.codes import approval_code
from opendefence_core.api.lib.uids import compact
from opendefence_core.api.lib.users import state_of
from tests.factories import accept_certificate, make_client_certificate, make_group, make_role, make_user, uid
from tests.fakes import FakeList

client = TestClient(app)


def user_id(name: str) -> str:
    """REST id of the object the factories build under this name."""
    return compact(uid(name))


def role_ref(name: str) -> dict[str, str]:
    """RoleRef body for the role the factories build under this name."""
    return {"id": user_id(name), "name": name, "displayName": name}


def group_ref(name: str, parent: str | None = None) -> dict[str, str | None]:
    """GroupRef body for the group the factories build under this name."""
    return {"id": user_id(name), "name": name, "displayName": name, "parentId": user_id(parent) if parent else None}


@pytest.fixture
def users(monkeypatch: pytest.MonkeyPatch, jwt_key: object) -> Iterator[list[User]]:
    """One user in each state, authenticated as the active one. Names differ from callsigns."""
    _ = jwt_key
    now = datetime.now(UTC)
    active = make_user(
        "user-1",
        callsign="alpha1",
        roles=["admin"],
        groups=["squad"],
        effective_roles=["comms", "medic", "admin"],
        effective_groups=["squad", "battalion"],
        approved_at=now,
    )
    accept_certificate(active, make_client_certificate("alpha1", "urn:uuid:1"))
    hierarchy = [make_group("battalion", roles=["comms"]), make_group("squad", parent="battalion", roles=["medic"])]
    store = [
        make_user("user-2", callsign="bravo2"),
        active,
        make_user("user-3", callsign="charl3", approved_at=now, revoked_at=now),
    ]

    async def async_list(cls: type[User], **kwargs: object) -> FakeList[User]:
        _ = cls, kwargs
        return FakeList(store)

    async def async_update(self: User, dry_run: bool = False) -> User:
        _ = dry_run
        return self

    async def group_list(cls: type[Group], **kwargs: object) -> FakeList[Group]:
        _ = cls, kwargs
        return FakeList(hierarchy)

    async def role_list(cls: type[Role], **kwargs: object) -> FakeList[Role]:
        _ = cls, kwargs
        return FakeList([make_role(name) for name in ("medic", "comms", "admin")])

    monkeypatch.setattr(Group, "async_list", classmethod(group_list))
    monkeypatch.setattr(Role, "async_list", classmethod(role_list))
    monkeypatch.setattr(User, "async_list", classmethod(async_list))
    monkeypatch.setattr(User, "async_update", async_update)
    app.dependency_overrides[admin_user] = app.dependency_overrides[mtls_user] = lambda: active
    yield store
    app.dependency_overrides.clear()


def test_users_need_a_token() -> None:
    """The endpoints are authenticated."""
    assert client.get("/api/v3/users").status_code == 401


def test_me(users: list[User]) -> None:
    """The caller sees their own identity, state, and role names."""
    _ = users
    response = client.get("/api/v3/users/me")
    assert response.status_code == 200
    assert response.json() == {
        "id": user_id("user-1"),
        "name": "user-1",
        "callsign": "alpha1",
        "state": "active",
        "approved": True,
        "roles": [role_ref("admin")],
        "effectiveRoles": [role_ref("comms"), role_ref("medic"), role_ref("admin")],
    }


def test_me_separates_granted_roles_from_direct_ones(users: list[User]) -> None:
    """Roles a group grants reach the caller without ever becoming direct ones."""
    _ = users
    body = client.get("/api/v3/users/me").json()
    granted = {role["name"] for role in body["effectiveRoles"]} - {role["name"] for role in body["roles"]}
    assert granted == {"medic", "comms"}


def test_read_users(users: list[User]) -> None:
    """Listing carries the state."""
    _ = users
    response = client.get("/api/v3/users")
    assert response.status_code == 200
    assert [(user["id"], user["state"]) for user in response.json()] == [
        (user_id("user-2"), "pending"),
        (user_id("user-1"), "active"),
        (user_id("user-3"), "revoked"),
    ]


def test_state_pending_when_approved_without_certificate() -> None:
    """An approved User with no user certificate is pending."""
    assert state_of(make_user(approved_at=datetime.now(UTC))) == "pending"


def test_state_pending_when_the_certificate_expired() -> None:
    """An approved User whose only certificate is no longer valid is pending."""
    user = make_user(approved_at=datetime.now(UTC))
    accept_certificate(user, make_client_certificate("alpha1", "urn:uuid:1"))
    assert state_of(user) == "active"
    assert user.metadata is not None and user.metadata.annotations is not None
    key = next(iter(user.metadata.annotations))
    record = json.loads(user.metadata.annotations[key])
    record["accepted"][0]["notAfter"] = "2000-01-01T00:00:00+00:00"
    user.metadata.annotations[key] = json.dumps(record)
    assert state_of(user) == "pending"


def test_state_active_when_approved_with_certificate() -> None:
    """An approved User with a valid user certificate is active."""
    user = make_user(approved_at=datetime.now(UTC))
    accept_certificate(user, make_client_certificate("alpha1", "urn:uuid:1"))
    assert state_of(user) == "active"


def test_state_pending_without_approval_even_with_certificate() -> None:
    """A certificate alone does not make a User active."""
    user = make_user()
    accept_certificate(user, make_client_certificate("alpha1", "urn:uuid:1"))
    assert state_of(user) == "pending"


def test_state_revoked_wins() -> None:
    """A revoked User is revoked, whatever else holds."""
    now = datetime.now(UTC)
    user = make_user(approved_at=now, revoked_at=now)
    accept_certificate(user, make_client_certificate("alpha1", "urn:uuid:1"))
    assert state_of(user) == "revoked"


def test_users_response_has_approved(users: list[User]) -> None:
    """The response says whether the User is approved, apart from the state."""
    _ = users
    assert [(user["id"], user["approved"]) for user in client.get("/api/v3/users").json()] == [
        (user_id("user-2"), False),
        (user_id("user-1"), True),
        (user_id("user-3"), True),
    ]


def test_users_never_carry_the_approval_code(users: list[User]) -> None:
    """No user response carries an approval code."""
    _ = users
    bodies = [*client.get("/api/v3/users").json(), client.get("/api/v3/users/me").json()]
    assert all("approvalCode" not in body for body in bodies)


def test_read_users_by_state(users: list[User]) -> None:
    """The state filter narrows the listing."""
    _ = users
    response = client.get("/api/v3/users", params={"state": "pending"})
    assert [user["id"] for user in response.json()] == [user_id("user-2")]


def test_read_user(users: list[User]) -> None:
    """A user is read by id, in either accepted form."""
    _ = users
    assert client.get(f"/api/v3/users/{user_id('user-2')}").json()["callsign"] == "bravo2"
    assert client.get(f"/api/v3/users/{uid('user-2')}").json()["callsign"] == "bravo2"


def test_read_user_rejects_names_and_callsigns(users: list[User]) -> None:
    """Neither the resource name nor the callsign addresses a user any more."""
    _ = users
    assert client.get("/api/v3/users/user-2").status_code == 422
    assert client.get("/api/v3/users/bravo2").status_code == 422


def test_unknown_user(users: list[User]) -> None:
    """An id no user holds is 404."""
    _ = users
    assert client.get(f"/api/v3/users/{user_id('user-99')}").status_code == 404


def test_rename_user(users: list[User]) -> None:
    """A rename changes the callsign and keeps the id."""
    _ = users
    response = client.patch(f"/api/v3/users/{user_id('user-2')}", json={"callsign": "delta4"})
    assert response.status_code == 200
    assert response.json()["id"] == user_id("user-2")
    assert response.json()["callsign"] == "delta4"


def test_rename_keeps_its_own_callsign(users: list[User]) -> None:
    """Renaming to the callsign the user already holds is not a conflict."""
    _ = users
    assert client.patch(f"/api/v3/users/{user_id('user-2')}", json={"callsign": "bravo2"}).status_code == 200


def test_rename_to_a_taken_callsign(users: list[User]) -> None:
    """A callsign another user holds is 409."""
    _ = users
    assert client.patch(f"/api/v3/users/{user_id('user-2')}", json={"callsign": "alpha1"}).status_code == 409


def test_rename_to_a_callsign_taken_in_another_case(users: list[User]) -> None:
    """Callsigns are compared folded, so case alone does not free one."""
    _ = users
    assert client.patch(f"/api/v3/users/{user_id('user-2')}", json={"callsign": "ALPHA1"}).status_code == 409


def test_rename_can_change_only_the_case(users: list[User]) -> None:
    """A user may recase its own callsign, and it is stored as typed."""
    _ = users
    response = client.patch(f"/api/v3/users/{user_id('user-2')}", json={"callsign": "Bravo2"})
    assert response.status_code == 200
    assert response.json()["callsign"] == "Bravo2"


def test_rename_revoked_user(users: list[User]) -> None:
    """A revoked user keeps its callsign."""
    _ = users
    assert client.patch(f"/api/v3/users/{user_id('user-3')}", json={"callsign": "delta4"}).status_code == 409


def test_rename_rejects_bad_callsign(users: list[User]) -> None:
    """Callsigns must match the User callsign pattern."""
    _ = users
    assert client.patch(f"/api/v3/users/{user_id('user-2')}", json={"callsign": "Not Valid!"}).status_code == 422


def test_read_user_roles(users: list[User]) -> None:
    """Direct roles by default, group grants only when asked."""
    _ = users
    alpha = user_id("user-1")
    assert client.get(f"/api/v3/users/{alpha}/roles").json() == [role_ref("admin")]
    effective = client.get(f"/api/v3/users/{alpha}/roles", params={"effective": "true"})
    assert effective.json() == [role_ref("comms"), role_ref("medic"), role_ref("admin")]


def test_read_user_groups(users: list[User]) -> None:
    """Effective groups add the ancestors of the direct ones."""
    _ = users
    alpha = user_id("user-1")
    assert client.get(f"/api/v3/users/{alpha}/groups").json() == [group_ref("squad", "battalion")]
    effective = client.get(f"/api/v3/users/{alpha}/groups", params={"effective": "true"})
    assert effective.json() == [group_ref("squad", "battalion"), group_ref("battalion")]


def test_give_and_take_user_role(users: list[User]) -> None:
    """Direct role assignment is idempotent both ways."""
    _ = users
    bravo, medic = user_id("user-2"), user_id("medic")
    given = client.put(f"/api/v3/users/{bravo}/roles/{medic}")
    assert given.status_code == 200
    assert given.json()["roles"] == [role_ref("medic")]
    assert client.put(f"/api/v3/users/{bravo}/roles/{medic}").json()["roles"] == [role_ref("medic")]
    assert client.delete(f"/api/v3/users/{bravo}/roles/{medic}").status_code == 204
    assert client.delete(f"/api/v3/users/{bravo}/roles/{medic}").status_code == 204
    assert client.get(f"/api/v3/users/{bravo}").json()["roles"] == []


def test_give_unknown_role(users: list[User]) -> None:
    """A role that does not exist is 404."""
    _ = users
    assert client.put(f"/api/v3/users/{user_id('user-2')}/roles/{user_id('missing')}").status_code == 404


def test_approve_and_revoke(users: list[User]) -> None:
    """Approving and revoking move the user between states."""
    _ = users
    target = user_id("user-2")
    code = approval_code(users[0])
    approved = client.post(f"/api/v3/users/{target}/approve", json={"approvalCode": code})
    assert approved.json()["state"] == "pending"
    assert approved.json()["approved"] is True
    assert client.post(f"/api/v3/users/{target}/revoke").json()["state"] == "revoked"


def test_approve_rejects_a_wrong_approval_code(users: list[User]) -> None:
    """A wrong code approves nobody."""
    _ = users
    target = user_id("user-2")
    assert client.post(f"/api/v3/users/{target}/approve", json={"approvalCode": "NOPE"}).status_code == 403
    assert client.get(f"/api/v3/users/{target}").json()["state"] == "pending"


def test_approve_rejects_the_code_of_another_user(users: list[User]) -> None:
    """A code approves only the user who shows it."""
    code = approval_code(users[1])
    assert client.post(f"/api/v3/users/{user_id('user-2')}/approve", json={"approvalCode": code}).status_code == 403


def test_cannot_revoke_yourself(users: list[User]) -> None:
    """An admin cannot revoke their own access, named by either form of their id."""
    _ = users
    assert client.post(f"/api/v3/users/{user_id('user-1')}/revoke").status_code == 409
    assert client.post(f"/api/v3/users/{uid('user-1')}/revoke").status_code == 409


def test_approve_unknown_user(users: list[User]) -> None:
    """An id no user holds is 404 before anything is written."""
    _ = users
    sent = {"approvalCode": "ABCD1234"}
    assert client.post(f"/api/v3/users/{user_id('user-99')}/approve", json=sent).status_code == 404
