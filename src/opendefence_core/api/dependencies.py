"""FastAPI dependencies shared by the routes."""

from collections.abc import Mapping
from typing import Annotated

import jwt
from cloudcoil.errors import ResourceNotFound
from cryptography.hazmat.primitives import hashes
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from lib_opendefence_core.models.v1alpha1 import Group, User
from opendefence_core.api.lib.groups import ancestry, given_roles
from opendefence_core.api.lib.jwt import decode
from opendefence_core.api.lib.mtls import CLIENT_CERT_HEADER, certificate_user, leaf_certificate
from opendefence_core.api.lib.uids import by_name
from opendefence_core.naming import ADMIN_ROLE, GROUP_ADMIN_ROLE

bearer = HTTPBearer(auto_error=False)
ClientCertificateHeader = Annotated[str | None, Header(alias=CLIENT_CERT_HEADER, include_in_schema=False)]


async def _user_from_token(token: str) -> User | None:
    try:
        claims = decode(token)
        user = await User.async_get(claims["sub"])
    except jwt.InvalidTokenError, ResourceNotFound:
        return None
    # The User name is the identity (ADR 0002): a restore gives a new UID, and the name still finds the User
    if user.spec.revoked_at:
        return None
    return user


async def jwt_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> User:
    """User the enrollment token was issued to; 401 unless it is valid and the user is not revoked."""
    user = await _user_from_token(credentials.credentials) if credentials else None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    return user


JWTUser = Annotated[User, Depends(jwt_user)]


async def mtls_user(header: ClientCertificateHeader = None) -> User:
    """User whose user certificate was passed from the proxy; 401 unless that certificate is still accepted."""
    if not header:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    try:
        leaf = leaf_certificate(header)
    except ValueError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED) from exc
    user = await certificate_user(leaf)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    return user


MTLSUser = Annotated[User, Depends(mtls_user)]


async def login_fingerprint(_: MTLSUser, header: ClientCertificateHeader = None) -> str:
    """SHA-256 of the user certificate that the caller is logged in with. mtls_user accepted it already."""
    return leaf_certificate(header or "").fingerprint(hashes.SHA256()).hex()


LoginFingerprint = Annotated[str, Depends(login_fingerprint)]


def _holds(user: User, *roles: str) -> bool:
    """Whether the user holds one of the roles, directly or through a group."""
    return user.status is not None and any(role.name in roles for role in user.status.effective_roles)


def is_admin(user: User) -> bool:
    """Whether the user holds the admin role, directly or through a group."""
    return _holds(user, ADMIN_ROLE)


async def admin_user(user: MTLSUser) -> User:
    """Certificate user who holds the admin role, directly or through a group; 403 otherwise."""
    if not is_admin(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    return user


AdminUser = Annotated[User, Depends(admin_user)]


def manages(user: User, group: Group | None, groups: Mapping[str, Group]) -> bool:
    """Whether the user manages the group. None is the top level: only admin and group-admin manage it.

    The managers of the group and of each ancestor manage it. The specs decide, so a removed manager loses
    the rights at once. The User name is the identity (ADR 0002).
    """
    if _holds(user, ADMIN_ROLE, GROUP_ADMIN_ROLE):
        return True
    return group is not None and any(
        ref.name == user.name for member in ancestry(group, groups) for ref in member.spec.assigned_managers
    )


def require_admin_for_admin_roles(user: User, group: Group, groups: Mapping[str, Group]) -> None:
    """403 unless the user holds admin, when the group or an ancestor gives admin or group-admin.

    A manager or group-admin must not give these Roles to anybody, themselves included, or take them away.
    """
    if given_roles(group, groups) & {ADMIN_ROLE, GROUP_ADMIN_ROLE} and not is_admin(user):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Only an admin can change a Group that gives admin or group-admin"
        )


async def group_map() -> dict[str, Group]:
    """Every Group by name. FastAPI caches it, so the guard and the route share one list per request."""
    return await by_name(Group)


GroupMap = Annotated[dict[str, Group], Depends(group_map)]


async def group_manager(user: MTLSUser, groups: GroupMap) -> User:
    """Certificate user who manages at least one group; 403 otherwise. Each route checks the group itself."""
    if not manages(user, None, groups) and not any(manages(user, group, groups) for group in groups.values()):
        raise HTTPException(status.HTTP_403_FORBIDDEN)
    return user


GroupManager = Annotated[User, Depends(group_manager)]
