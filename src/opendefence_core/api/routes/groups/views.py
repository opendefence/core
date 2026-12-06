"""Group management endpoints."""

from collections.abc import Awaitable, Mapping

from cloudcoil.errors import APIError, ResourceConflict
from fastapi import APIRouter, Depends, HTTPException, status

from lib_opendefence_core.models.v1alpha1 import Group, Role, User
from opendefence_core.api.dependencies import (
    GroupManager,
    GroupMap,
    admin_user,
    group_manager,
    manages,
    require_admin_for_admin_roles,
)
from opendefence_core.api.lib.groups import (
    add_manager,
    add_member,
    create_group,
    delete_group,
    grant_role,
    list_groups,
    members,
    remove_manager,
    remove_member,
    revoke_role,
    update_group,
)
from opendefence_core.api.lib.uids import ObjectId, by_name
from opendefence_core.api.lookups import group_or_404, role_or_404, user_or_404
from opendefence_core.api.routes.groups.schema import CreateGroupRequest, GroupResponse, UpdateGroupRequest
from opendefence_core.api.routes.users.schema import UserResponse
from opendefence_core.api.schema import UserSummary

# Managers and group-admins manage members and child groups; the rest stays with the admin
manager_router = APIRouter(prefix="/groups", dependencies=[Depends(group_manager)])
admin_router = APIRouter(prefix="/groups", dependencies=[Depends(admin_user)])


async def _admitted[T](write: Awaitable[T]) -> T:
    """Report a controller admission denial, such as a parent cycle, as a conflict."""
    try:
        return await write
    except ResourceConflict:
        raise
    except APIError as exc:
        if exc.status_code == status.HTTP_403_FORBIDDEN:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        raise


async def _parent_name(parent_id: str | None) -> str | None:
    """Resource name of the parent the caller named by id, or None for a root group."""
    return (await group_or_404(parent_id)).name if parent_id else None


def _require_manager(caller: User, group: Group | None, groups: Mapping[str, Group]) -> None:
    """403 unless the caller manages the group, or the top level for None."""
    if not manages(caller, group, groups):
        raise HTTPException(status.HTTP_403_FORBIDDEN)


async def _managed_or_404(caller: User, group_id: str, groups: Mapping[str, Group]) -> Group:
    """Group by id, or 404; 403 unless the caller manages it."""
    group = await group_or_404(group_id)
    _require_manager(caller, group, groups)
    return group


async def _member_change_or_404(caller: User, group_id: str, groups: Mapping[str, Group]) -> Group:
    """Group by id, or 404; 403 unless the caller may change its members."""
    group = await _managed_or_404(caller, group_id, groups)
    require_admin_for_admin_roles(caller, group, groups)
    return group


async def _response(group: Group, groups: Mapping[str, Group] | None = None) -> GroupResponse:
    """Group response with everything it references resolved to ids. Pass `groups` only when nothing was written."""
    if groups is None:
        groups = await by_name(Group)
    return GroupResponse.from_resource(group, groups, await by_name(Role), await by_name(User))


@manager_router.get("")
async def read_groups(caller: GroupManager, groups: GroupMap) -> list[GroupResponse]:
    """Groups the caller manages: every group for admin and group-admin."""
    roles, users = await by_name(Role), await by_name(User)
    return [
        GroupResponse.from_resource(group, groups, roles, users)
        for group in await list_groups()
        if manages(caller, group, groups)
    ]


@manager_router.post("", status_code=status.HTTP_201_CREATED)
async def add_group(request: CreateGroupRequest, caller: GroupManager, groups: GroupMap) -> GroupResponse:
    """Create a group. A manager of the parent may create a child group; a top-level group needs admin or group-admin."""
    parent = await group_or_404(request.parent_id) if request.parent_id else None
    _require_manager(caller, parent, groups)
    try:
        group = await _admitted(create_group(request.name, request.to_spec(parent.name if parent else None)))
    except ResourceConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT) from exc
    return await _response(group)


@manager_router.get("/{group_id}")
async def read_group(group_id: ObjectId, caller: GroupManager, groups: GroupMap) -> GroupResponse:
    """Group by id."""
    return await _response(await _managed_or_404(caller, group_id, groups), groups)


@admin_router.patch("/{group_id}")
async def patch_group(group_id: ObjectId, request: UpdateGroupRequest) -> GroupResponse:
    """Change the display name or move the group in the hierarchy."""
    group = await group_or_404(group_id)
    parent = await _parent_name(request.parent_id) if request.sends_parent() else None
    try:
        updated = await _admitted(update_group(group, request.apply(group.spec, parent)))
    except ResourceConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT) from exc
    return await _response(updated)


@manager_router.delete("/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_group(group_id: ObjectId, caller: GroupManager, groups: GroupMap) -> None:
    """Delete a group that has no child groups, members, or invites.

    A manager of the parent may delete a child group; a top-level group needs admin or group-admin.
    """
    group = await group_or_404(group_id)
    parent = group.spec.assigned_parent
    _require_manager(caller, groups.get(parent.name) if parent else None, groups)
    require_admin_for_admin_roles(caller, group, groups)
    await _admitted(delete_group(group))


@manager_router.get("/{group_id}/members")
async def read_group_members(group_id: ObjectId, caller: GroupManager, groups: GroupMap) -> list[UserSummary]:
    """Users that name the group directly."""
    group = await _managed_or_404(caller, group_id, groups)
    return [UserSummary.of(user) for user in await members(group.name or "")]


@manager_router.put("/{group_id}/members/{user_id}")
async def add_group_member(
    group_id: ObjectId, user_id: ObjectId, caller: GroupManager, groups: GroupMap
) -> UserResponse:
    """Put the user in the group."""
    group = await _member_change_or_404(caller, group_id, groups)
    user = await user_or_404(user_id)
    return UserResponse.from_resource(await add_member(user, group.name or ""), await by_name(Role))


@manager_router.delete("/{group_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_group_member(group_id: ObjectId, user_id: ObjectId, caller: GroupManager, groups: GroupMap) -> None:
    """Take the user out of the group."""
    group = await _member_change_or_404(caller, group_id, groups)
    await remove_member(await user_or_404(user_id), group.name or "")


@admin_router.put("/{group_id}/roles/{role_id}")
async def grant_group_role(group_id: ObjectId, role_id: ObjectId) -> GroupResponse:
    """Make the group grant the role to its effective members."""
    group = await group_or_404(group_id)
    role = await role_or_404(role_id)
    return await _response(await _admitted(grant_role(group, role.name or "")))


@admin_router.delete("/{group_id}/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_group_role(group_id: ObjectId, role_id: ObjectId) -> None:
    """Stop the group granting the role."""
    group = await group_or_404(group_id)
    role = await role_or_404(role_id)
    await _admitted(revoke_role(group, role.name or ""))


@admin_router.put("/{group_id}/managers/{user_id}")
async def add_group_manager(group_id: ObjectId, user_id: ObjectId) -> GroupResponse:
    """Make the user a manager of the group."""
    group = await group_or_404(group_id)
    user = await user_or_404(user_id)
    return await _response(await _admitted(add_manager(group, user.name or "")))


@admin_router.delete("/{group_id}/managers/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_group_manager(group_id: ObjectId, user_id: ObjectId) -> None:
    """Stop the user managing the group."""
    group = await group_or_404(group_id)
    user = await user_or_404(user_id)
    await _admitted(remove_manager(group, user.name or ""))


router = APIRouter(tags=["groups"])
router.include_router(manager_router)
router.include_router(admin_router)
