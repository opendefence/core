"""User endpoints."""

from secrets import compare_digest

from fastapi import APIRouter, Depends, HTTPException, status

from lib_opendefence_core.models.v1alpha1 import Group, Role
from opendefence_core.api.dependencies import AdminUser, LoginFingerprint, MTLSUser, admin_user, mtls_user
from opendefence_core.api.lib.codes import approval_code
from opendefence_core.api.lib.roles import assign_role, unassign_role
from opendefence_core.api.lib.uids import ObjectId, by_name
from opendefence_core.api.lib.users import (
    CallsignTaken,
    UserState,
    approve,
    check_callsign,
    list_users,
    rename,
    revoke,
)
from opendefence_core.api.lookups import role_or_404, user_or_404
from opendefence_core.api.routes.certificates.schema import UserCertificateResponse
from opendefence_core.api.routes.users.schema import ApproveUserRequest, RenameUserRequest, UserResponse
from opendefence_core.api.schema import GroupRef, RoleRef

mtls_router = APIRouter(prefix="/users", dependencies=[Depends(mtls_user)])
admin_router = APIRouter(prefix="/users", dependencies=[Depends(admin_user)])


@mtls_router.get("/me")
async def read_me(user: MTLSUser) -> UserResponse:
    """The calling user, identified by their user certificate."""
    return UserResponse.from_resource(user, await by_name(Role))


@mtls_router.get("/me/certificates")
async def read_my_certificates(user: MTLSUser, login: LoginFingerprint) -> list[UserCertificateResponse]:
    """Every certificate of the calling user, also the withdrawn ones."""
    return UserCertificateResponse.list_of(user, login)


@admin_router.get("")
async def read_users(state: UserState | None = None) -> list[UserResponse]:
    """Users on the platform by state"""
    users = await list_users(state)
    roles = await by_name(Role)
    return [UserResponse.from_resource(user, roles) for user in users]


@admin_router.get("/{user_id}")
async def read_user(user_id: ObjectId) -> UserResponse:
    """User by id."""
    user = await user_or_404(user_id)
    return UserResponse.from_resource(user, await by_name(Role))


@admin_router.patch("/{user_id}")
async def rename_user(user_id: ObjectId, request: RenameUserRequest) -> UserResponse:
    """Change the user's callsign."""
    user = await user_or_404(user_id)
    if user.spec.revoked_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="A revoked user cannot be renamed.")
    try:
        await check_callsign(request.callsign, excluding=user.name)
    except CallsignTaken as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="The callsign is taken.") from exc
    renamed = await rename(user, request.callsign)
    return UserResponse.from_resource(renamed, await by_name(Role))


@admin_router.get("/{user_id}/roles")
async def read_user_roles(user_id: ObjectId, effective: bool = False) -> list[RoleRef]:
    """Roles held directly, or every role once group grants are counted."""
    user = await user_or_404(user_id)
    roles = await by_name(Role)
    if not effective:
        return RoleRef.resolve(user.spec.assigned_roles, roles)
    return RoleRef.resolve(user.status.effective_roles if user.status else [], roles)


@admin_router.put("/{user_id}/roles/{role_id}")
async def give_user_role(user_id: ObjectId, role_id: ObjectId) -> UserResponse:
    """Give the role to the user directly."""
    user = await user_or_404(user_id)
    role = await role_or_404(role_id)
    assigned = await assign_role(user, role.name or "")
    return UserResponse.from_resource(assigned, await by_name(Role))


@admin_router.delete("/{user_id}/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def take_user_role(user_id: ObjectId, role_id: ObjectId) -> None:
    """Take the direct role away. A group may still grant it."""
    user = await user_or_404(user_id)
    role = await role_or_404(role_id)
    await unassign_role(user, role.name or "")


@admin_router.get("/{user_id}/groups")
async def read_user_groups(user_id: ObjectId, effective: bool = False) -> list[GroupRef]:
    """Groups joined directly, or those plus every ancestor of them."""
    user = await user_or_404(user_id)
    groups = await by_name(Group)
    if not effective:
        return GroupRef.resolve(user.spec.assigned_groups, groups)
    return GroupRef.resolve(user.status.effective_groups if user.status else [], groups)


@admin_router.post("/{user_id}/approve")
async def approve_user(user_id: ObjectId, request: ApproveUserRequest) -> UserResponse:
    """Approve the user"""
    user = await user_or_404(user_id)
    if not compare_digest(approval_code(user).encode(), request.approval_code.encode()):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Invalid approval code for this user.")
    return UserResponse.from_resource(await approve(user), await by_name(Role))


@admin_router.post("/{user_id}/revoke")
async def revoke_user(user_id: ObjectId, caller: AdminUser) -> UserResponse:
    """Revoke the user"""
    user = await user_or_404(user_id)
    if caller.metadata is not None and caller.metadata.uid == user_id:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="You cannot revoke yourself.")
    return UserResponse.from_resource(await revoke(user), await by_name(Role))


router = APIRouter(tags=["users"])
# Before admin_router, so /me matches before /{user_id}
router.include_router(mtls_router)
router.include_router(admin_router)
